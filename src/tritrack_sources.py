"""Approved public source pairs and conservative schedule extraction."""
import json
import re
from urllib.request import build_opener

from .cherry import FIXTURE, fixture_reader
from .cherry_source import DATE, GUIDE, LIST, NoRedirect, Page, collect, detail_number, timestamp

from .race_plans import PLANS, SOURCES


def read_public(url):
    if url != LIST and not any(url in plan.primary + plan.urls or (plan.detail and plan.detail(url))
                                  for plan in PLANS.values()):
        raise ValueError("허용 주소")
    with build_opener(NoRedirect()).open(url, timeout=8) as response:
        body = response.read(2_000_001)
        if len(body) > 2_000_000:
            raise ValueError("응답 크기")
        charset = response.headers.get_content_charset()
        if not charset:
            meta = re.search(br"charset=[\s\x22\x27]*([a-zA-Z0-9_-]+)", body[:4096], re.I)
            charset = meta[1].decode("ascii") if meta else "utf-8"
        try:
            return body.decode(charset)
        except LookupError as exc:
            raise ValueError("본문 인코딩 확인 필요") from exc


# 261205TT005U_FIX02: 요강의 링크 제목은 본문 회차·대회일의 근거에서 제외한다.
class GuidePage(Page):
    def handle_data(self, data):
        if self.anchor is None:
            super().handle_data(data)


# 261205TT005U_FIX02: 단일 요강의 회차와 일시를 짝짓고 더 새 공지만 먼저 게시된 전환기는 보류한다.
def guide_edition(pattern, guide, titles):
    editions = set(re.findall(pattern, guide))
    if len(editions) != 1 or len(re.findall(r"대회일시\s*" + DATE, guide)) != 1:
        return None
    edition = int(editions.pop())
    if any(int(n) > edition for title in titles for n in re.findall(pattern, title)):
        return None
    return edition


def snapshot(name, live, read=read_public, layout=None, overrides=None):
    guide, notice = SOURCES[name]
    layout = layout or name
    if layout == "경주벚꽃마라톤":
        details = []
        def cherry_page(url):
            if url not in (GUIDE, LIST):
                if not detail_number(url) or len(details) >= 3:
                    raise Pending("공지 상세 범위 또는 건수 확인 필요")
                details.append(url)
                return read(url)
            return read(guide if url == GUIDE else LIST)
        edition, rows, issues = collect(cherry_page if live else fixture_reader(FIXTURE), "접수|참가비|일정",
                                        gaps_only=overrides is not None, overrides=overrides)
        if overrides is not None and edition and any(issues.values()) and all(" 확인: 요강 " in message for entries in issues.values() for _,message in entries):
            for course,row in rows.items():
                for field, proofs in row.get("comparisons",{}).items():
                    if any(p["value"] != row[field] for p in proofs):
                        row.setdefault("field_status",{})[field] = "근거 불일치"
            return edition, rows, "종목별 보완 근거 불일치"
        if overrides is not None and edition and any(issues.values()):
            messages = [msg for entries in issues.values() for _,msg in entries]
            reason = "날짜 순서 오류" if any("순서" in msg for msg in messages) else "자료 누락·추출 실패"
            return edition, rows, reason
        return (None if any(issues.values()) else edition), rows, "종목 일정 근거 불일치" if any(issues.values()) else ""
    if live:
        guide_parser = GuidePage if layout in ("서울하프마라톤", "양평마라톤") else Page
        guide_text = guide_parser(read(guide)).text
        listing = Page(read(notice))
        notice_text = listing.text
        # 261205TT005U_FIX02: 서로 다른 게시물 제목의 회차와 변경 문구가 합쳐지지 않도록 경계를 유지한다.
        titles = [title for _, title in listing.links] or listing.parts
    else:
        samples = json.loads((FIXTURE.parent / "tritrack.json").read_text())
        guide_text, notice_text = samples[name]
        titles = (notice_text or "").splitlines()
        if guide_text is None:
            raise OSError("fixture unavailable")
    if not guide_text or not notice_text:
        raise ValueError("빈 페이지")
    if layout == "고양특례시하프마라톤":
        match = re.search(r"본접수 안내\s*접수 기간\s*:\s*([^~]+~\s*\d+일\([월화수목금토일]\)\s*\d+시)", guide_text)
        rows = {"본접수": {"원문 일정": match[1]}} if match else {}
        return None, rows, "종목별 적용 범위와 상시 접수 공지 확인 필요"
    if layout == "서울하프마라톤":
        race = re.search(r"대회일시\s*(" + DATE + ")", guide_text)
        rows = {}
        for course, label in (("하프", r"Half\s*(?:\(21\.0975km\))?"), ("10K", "10km")):
            match = re.search(label + r"\s*참가신청\s*:\s*(" + DATE + r")\s*~\s*※?\s*선착순 마감", guide_text, re.I)
            # 261205TT005U_FIX01: 대회일·종목이 확인되면 접수 시작 누락도 해당 필드에만 표시한다.
            if race and re.search(label, guide_text, re.I):
                rows[course] = dict(race=timestamp(race[1]), start=timestamp(match[1]) if match else None,
                                    close="선착순 마감" if match else None)
        if rows and all(r["race"] for r in rows.values()):
            # 261205TT005U_FIX02: 같은 회차가 명시된 개별 공지에만 추가 접수·일정 변경 표시를 연결한다.
            pattern = r"(?<!\d)(\d{4})\s*" + re.escape(name)
            edition = guide_edition(pattern, guide_text, titles)
            current_change = any(set(re.findall(pattern, title)) == {str(edition)}
                                 and re.search(r"추가\s*(?:참가신청|접수)|일정\s*변경", title)
                                 for title in titles)
            reason = "추가 접수 공지 확인 필요" if current_change else ""
            for row in rows.values():
                if not row["start"] or row["start"] > row["race"]:
                    row["start"] = None
                    reason = "접수 일정 확인 필요"
            return edition, rows, reason if edition else "공식 회차 확인 필요"
    if layout == "양평마라톤":
        race = re.search(r"대회일시\s*(" + DATE + ")", guide_text)
        courses = re.search(r"참가부문\s*([가-힣a-zA-Z0-9 ,]+코스)", guide_text)
        if race and courses:
            period = re.search(r"접수기간\s*(\d+월\s*\d+일\([월화수목금토일]\)\s*\d+시)", guide_text)
            rows = {c.strip(): dict(race=timestamp(race[1]), start_text=period[1] if period else None)
                    for c in courses[1].split(",")}
            # 261205TT005U_FIX02: 양평의 대회일도 동일 요강에 명시된 회차에만 귀속한다.
            edition = guide_edition(r"제\s*(\d+)\s*회\s*양평이봉주마라톤", guide_text, titles)
            return edition, rows, "접수 연도·마감 확인 필요" if edition else "공식 회차 확인 필요"
    return None, {}, "공식 요강과 공지에서 회차·종목별 일정 확인 필요"


class Pending(Exception):
    pass
