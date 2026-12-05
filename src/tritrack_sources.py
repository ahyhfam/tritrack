"""Approved public source pairs and conservative schedule extraction."""
import json
import re
from urllib.request import build_opener

from .cherry import FIXTURE, fixture_reader
from .cherry_source import DATE, GUIDE, LIST, NoRedirect, Page, collect, timestamp

SOURCES = {
    "경주벚꽃마라톤": ("https://cherrymarathon.co.kr/info/index01.php", "https://cherrymarathon.co.kr/community/index01.php"),
    "쉬엄쉬엄 한강 3종 축제": ("https://www.sium-sium.com/festival-overview", "https://www.sium-sium.com/news"),
    "고양특례시하프마라톤": ("https://www.goyangmarathon.com/index", "https://www.goyangmarathon.com/44"),
    "서울하프마라톤": ("https://www.seoulhalfmarathon.com/rally/info.html", "https://board.chosun.com/nbrd/bbs/list.html?b_bbs_id=10006&branch=&pn=1"),
    "양평마라톤": ("https://www.hangangmarathon.net/new_sub01/page01.php", "https://www.hangangmarathon.net/new_sub02/page02.php"),
}
APPROVED = {url for pair in SOURCES.values() for url in pair}


def read_public(url):
    if url not in APPROVED:
        raise ValueError("허용 주소")
    with build_opener(NoRedirect()).open(url, timeout=8) as response:
        body = response.read(2_000_001)
        if len(body) > 2_000_000:
            raise ValueError("응답 크기")
        return body.decode(response.headers.get_content_charset() or "utf-8")


def snapshot(name, live, read=read_public):
    guide, notice = SOURCES[name]
    if name == "경주벚꽃마라톤":
        def cherry_page(url):
            if url not in (GUIDE, LIST):
                raise Pending("허용 목록 밖의 상세 공지 확인 필요")
            return read(guide if url == GUIDE else notice)
        edition, rows, issues = collect(cherry_page if live else fixture_reader(FIXTURE))
        return edition, rows, "종목 일정 확인 필요" if any(issues.values()) else ""
    if live:
        guide_text, notice_text = (Page(read(url)).text for url in (guide, notice))
    else:
        samples = json.loads((FIXTURE.parent / "tritrack.json").read_text())
        guide_text, notice_text = samples[name]
        if guide_text is None:
            raise OSError("fixture unavailable")
    if not guide_text or not notice_text:
        raise ValueError("빈 페이지")
    if name == "고양특례시하프마라톤":
        match = re.search(r"본접수 안내\s*접수 기간\s*:\s*([^~]+~\s*\d+일\([월화수목금토일]\)\s*\d+시)", guide_text)
        rows = {"본접수": {"원문 일정": match[1]}} if match else {}
        return None, rows, "종목별 적용 범위와 상시 접수 공지 확인 필요"
    if name == "서울하프마라톤":
        race = re.search(r"대회일시\s*(" + DATE + ")", guide_text)
        rows = {}
        for course, label in (("하프", r"Half\s*(?:\(21\.0975km\))?"), ("10K", "10km")):
            match = re.search(label + r"\s*참가신청\s*:\s*(" + DATE + r")\s*~\s*※?\s*선착순 마감", guide_text, re.I)
            # 261205TT005U_FIX01: 대회일·종목이 확인되면 접수 시작 누락도 해당 필드에만 표시한다.
            if race and re.search(label, guide_text, re.I):
                rows[course] = dict(race=timestamp(race[1]), start=timestamp(match[1]) if match else None,
                                    close="선착순 마감" if match else None)
        if rows and all(r["race"] for r in rows.values()):
            reason = "추가 접수 공지 확인 필요" if re.search(r"추가\s*(?:참가신청|접수)|일정\s*변경", notice_text) else ""
            for row in rows.values():
                if not row["start"] or row["start"] > row["race"]:
                    row["start"] = None
                    reason = "접수 일정 확인 필요"
            # 261205TT005U_FIX01: 공식 대회명에 붙은 단일 연도를 회차로 사용해 일정 이동과 구분한다.
            editions = set(re.findall(r"(20\d{2})\s*서울하프마라톤", guide_text + " " + notice_text))
            edition = int(editions.pop()) if len(editions) == 1 else None
            return edition, rows, reason if edition else "공식 회차 확인 필요"
    if name == "양평마라톤":
        race = re.search(r"대회일시\s*(" + DATE + ")", guide_text)
        courses = re.search(r"참가부문\s*([가-힣a-zA-Z0-9 ,]+코스)", guide_text)
        if race and courses:
            period = re.search(r"접수기간\s*(\d+월\s*\d+일\([월화수목금토일]\)\s*\d+시)", guide_text)
            rows = {c.strip(): dict(race=timestamp(race[1]), start_text=period[1] if period else None)
                    for c in courses[1].split(",")}
            # 261205TT005U_FIX01: 양평 공식 명칭의 회차 번호와 미확정 접수 연도를 분리한다.
            editions = set(re.findall(r"제\s*(\d+)\s*회\s*양평이봉주마라톤", guide_text + " " + notice_text))
            edition = int(editions.pop()) if len(editions) == 1 else None
            return edition, rows, "접수 연도·마감 확인 필요" if edition else "공식 회차 확인 필요"
    return None, {}, "공식 요강과 공지에서 회차·종목별 일정 확인 필요"


class Pending(Exception):
    pass
