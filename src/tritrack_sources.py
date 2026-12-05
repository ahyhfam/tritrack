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
            if match and race:
                rows[course] = dict(race=timestamp(race[1]), start=timestamp(match[1]), close="선착순 마감")
        if len(rows) == 2 and all(r["start"] and r["race"] and r["start"] <= r["race"] for r in rows.values()):
            reason = "추가 접수 공지 확인 필요" if re.search(r"추가\s*(?:참가신청|접수)|일정\s*변경", notice_text) else ""
            return int(rows["하프"]["race"][:4]), rows, reason
    if name == "양평마라톤":
        race = re.search(r"대회일시\s*(" + DATE + ")", guide_text)
        courses = re.search(r"참가부문\s*([가-힣a-zA-Z0-9 ,]+코스)", guide_text)
        if race and courses:
            period = re.search(r"접수기간\s*(\d+월\s*\d+일\([월화수목금토일]\)\s*\d+시)", guide_text)
            rows = {c.strip(): dict(race=timestamp(race[1]), start_text=period[1] if period else None)
                    for c in courses[1].split(",")}
            return None, rows, "접수 연도·마감 확인 필요"
    return None, {}, "공식 요강과 공지에서 회차·종목별 일정 확인 필요"


class Pending(Exception):
    pass
