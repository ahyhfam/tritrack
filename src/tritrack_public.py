"""Reviewed public supplements. Never navigate to an arbitrary discovered URL."""
from datetime import datetime
from http.client import HTTPException
import json
import re
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit

from .cherry_source import DATE, KST, LIST, Page, timestamp, detail_number
from .tritrack_sources import GuidePage, Pending, FIXTURE, SOURCES, read_public, snapshot

SPORT = "https://sports.seoul.go.kr/main/"
SEOUL = SPORT + "SP03140000_user/program_view.do"
FESTIVAL = SPORT + "SP03150000_user/program_view.do"
NEWS = "https://news.seoul.go.kr/culture/archives/532281"
BOARD = "https://www.hangangmarathon.net/bbs.php?bid=tb_bbs1&mode=&no="
CLOSING = BOARD.replace("&no=", "&mode=view&no=&no=190")
PRODUCT = "https://runable.me/product/3804?comp=2955"
# 261206TT001U_FIX01: 190번 목록 표기 두 가지를 원문 그대로 비교해 빈 키의 위치와 중복 개수를 보존한다.
CLOSING_HREFS = {
    form
    for url in (CLOSING, BOARD + "&mode=view&no=190")
    for form in (url, "/bbs.php?" + urlsplit(url).query)
}
EXTRA = {SEOUL, FESTIVAL, NEWS, BOARD, CLOSING, PRODUCT, LIST}


def yang_detail(url):
    return re.fullmatch(re.escape(CLOSING.rsplit("=", 1)[0]) + r"=[1-9]\d{0,7}", url) is not None


class Sources:
    def __init__(self, reader):
        self.reader = reader
        self.results = {}
        self.cache = {}

    def get(self, url):
        if url not in self.cache:
            status = {"url": url, "at": datetime.now(KST).isoformat(), "status": "조회"}
            self.results[url] = status
            try:
                self.cache[url] = self.reader(url)
            except (OSError, HTTPException, ValueError) as exc:
                status["status"] = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else "조회 실패"
                raise
        return self.cache[url]

    def optional(self, url, parser=Page):
        try:
            return parser(self.get(url))
        except (OSError, HTTPException, ValueError):
            return Page("")


def festival(sources):
    news = sources.optional(NEWS).text
    program = sources.optional(FESTIVAL).text
    edition = re.search(r"제(\d+)회\s*쉬엄쉬엄 한강 3종 축제", news)
    dates = re.search(r"행사기간\s*(\d{4})\.\s*(\d+)\.\s*(\d+)\.\([가-힣]\)\s*~\s*(\d{4})\.\s*(\d+)\.\s*(\d+)\.", program)
    short = re.search(r"행사기간\s*:\s*(\d+)\.(\d+)\.\([가-힣]\)\s*~\s*(\d+)\.(\d+)\.", news)
    if not (edition and dates and short and "행사명 쉬엄쉬엄 한강 3종 축제" in program):
        return None, {}, "추출 실패: 행사·회차·기간"
    y,m,d,ey,em,ed = map(int, dates.groups())
    if tuple(map(int, short.groups())) != (m,d,em,ed) or f"수정일 {y}-" not in news:
        return None, {}, "근거 불일치: 모집·행사 기간"
    start = re.search(r"본접수일정\s*(\d{4})\.\s*(\d+)\.\s*(\d+)\.\([가-힣]\)\s*(\d+):(\d+)\s*~\s*선착순 마감", program)
    courses = set(re.findall(r"(초급\s*\d+|중급|상급)\s*:\s*수영", program))
    if not courses or not start:
        return None, {}, "추출 실패: 경기 부문·본접수"
    rows = {c: dict(event_start=datetime(y,m,d).date().isoformat(), event_end=datetime(ey,em,ed).date().isoformat(),
                    start=datetime(*map(int,start.groups()), tzinfo=KST).isoformat(), close="선착순 마감",
                    pre_registration="마감" if "사전접수 마감" in program else None) for c in sorted(courses)}
    period = re.search(r"경기 참가자 모집.*?접수기간\s*:\s*([^*]{1,75})\s*\*선착순", news)
    news_start = re.search(r"접수기간\s*:\s*(\d+)\.(\d+)\.\([가-힣]\)\s*(\d+):(\d+)", news)
    if news_start and tuple(map(int, news_start.groups())) != tuple(map(int, start.groups()[1:])):
        return None, {}, "근거 불일치: 본접수 시작"
    for row in rows.values():
        if period:
            row["registration_text"] = period[1].strip()
    return int(edition[1]), rows, "행사 기간 확인·종목별 출발 시각 미공개"


def seoul_host(sources, guide, notice, edition, rows, reason, overrides):
    host_page = sources.optional(SEOUL)
    host = host_page.text
    ident = re.search(r"대회명\s*(\d{4}) 서울하프마라톤\s*일\s*시\s*(" + DATE + ")", host)
    if ident:
        number = int(ident[1])
        if edition and number < edition:
            return edition, reason
        # 261206TT001U_FIX01: 원요강의 지난 회차 탐색 링크를 현재 대회의 회차 표기로 사용하지 않는다.
        original = GuidePage(sources.get(guide)).text
        notice_page = Page(sources.get(notice))
        titles = [title for _, title in notice_page.links] or notice_page.parts
        marked = set(re.findall(r"(\d{4})\s*서울하프마라톤", original))
        newer = any(int(v) > number for title in titles for v in re.findall(r"(\d{4})\s*서울하프마라톤", title))
        # 261206TT001U_FIX01: 공식 접수처 링크와 두 요강의 종목·장소로 회차 미표기 본문의 행사 정체를 대조한다.
        official_sites = {"https://www.seoulhalfmarathon.com", "http://www.seoulhalfmarathon.com",
                          "https://seoulhalfmarathon.com", "http://seoulhalfmarathon.com"}
        linked_guide = any(href.rstrip("/") in official_sites for href, _ in host_page.links)
        matching_context = (linked_guide and set(rows) == {"하프", "10K"}
                            and re.search(r"출발장소\s*광화문광장", original)
                            and re.search(r"집결장소\s*광화문광장", host)
                            and re.search(r"대회종목\s*하프.*?10km", host, re.I))
        # 261206TT001U_FIX01: 같은 일시의 반복 표기는 합치되 다른 확정 일시가 하나라도 있으면 보류한다.
        guide_times = {timestamp(m[0]) for m in re.finditer(r"대회일시\s*" + DATE, original)}
        host_time = timestamp(ident[2])
        if (host_time and guide_times == {host_time} and not newer and marked <= {str(number)}
                and ("서울하프마라톤" in original or edition == number or matching_context)):
            edition = number
            overrides["edition"] = SEOUL
            if reason == "공식 회차 확인 필요":
                reason = "접수 공지 확인 필요"
        else:
            edition, reason = None, "근거 불일치: 공동 주최 회차·일시"
    return edition, reason


# 261206TT001U_FIX01: 공지 본문으로 확인한 190번은 목록의 읽기 동작을 실행하지 않고 고정 상세 주소로 연결한다.
class YangBoardPage(Page):
    closing_title = "참가신청은 4월 30일 까지 선착순 4천명 진행됩니다."
    read_action = re.compile(
        r"(?:javascript:\s*)?(?:go_?|board_?|fn_?)?(?:view|read)\s*"
        r"\(\s*(['\"]?)190\1\s*\)\s*;?", re.I)

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag == "a":
            attributes = dict(attrs)
            href = (attributes.get("href") or "").strip()
            action = (attributes.get("onclick") or "").strip()
            if href in ("", "#") and self.read_action.fullmatch(action):
                self.anchor = (CLOSING, [])
            elif not action and self.read_action.fullmatch(href):
                self.anchor = (CLOSING, [])
            elif action:
                self.anchor = ("", [])


def yang_notices(sources, edition, rows, reason, overrides):
    listing = sources.optional(BOARD, YangBoardPage)
    if not listing.text:
        edition, reason = None, "게시판 조회·추출 실패"
    if edition and any(int(n) > edition for n in re.findall(r"제(\d+)회\s*양평이봉주마라톤", listing.text)):
        edition, reason = None, "근거 불일치: 새 회차 공지"
    visited = set()
    for href, title in listing.links:
        url = urljoin(BOARD, href)
        title_editions = set(re.findall(r"제(\d+)회", title))
        # 261206TT001U_FIX01: 제28회 마감 제목·190번 주소가 함께 일치할 때만 승인한 상세 GET으로 연결한다.
        reviewed = edition == 28 and title.strip() == YangBoardPage.closing_title and href in CLOSING_HREFS
        if reviewed:
            url = CLOSING
        elif title.strip() == YangBoardPage.closing_title or url == CLOSING or href in CLOSING_HREFS:
            continue
        if not (edition and yang_detail(url) and (reviewed or title_editions == {str(edition)})
                and re.search(r"참가신청|접수", title) and url not in visited):
            continue
        if len(visited) == 3:
            edition, reason = None, "추출 실패: 상세 조회 한도"
            break
        visited.add(url)
        body = sources.optional(url).text
        marks = set(re.findall(r"제(\d+)회 양평이봉주마라톤", body))
        if len(marks) == 1 and int(next(iter(marks))) < edition:
            continue
        if marks != {str(edition)} or title.strip() not in body:
            edition, reason = None, "근거 불일치: 게시판 상세 회차·제목"
            break
        deadline = re.search(r"참가신청은\s*(\d+월\s*\d+일)\s*까지", body)
        if deadline:
            if any(row.get("general_close_text") not in (None, deadline[1]) for row in rows.values()):
                return None, "근거 불일치: 전체 마감 안내"
            for row in rows.values():
                row["general_close_text"] = deadline[1]
            overrides["general_close_text"] = url
        for course, row in rows.items():
            for label, key in (("시작", "start"), ("마감", "close")):
                value = re.search(re.escape(course) + r"\s*접수\s*" + label + r"\s*[:：]?\s*(" + DATE + ")", body)
                if value and timestamp(value[1]):
                    parsed = timestamp(value[1])
                    if (row.get(key) not in (None, parsed) or parsed > row["race"]
                            or (key == "close" and row.get("start", "") > parsed)):
                        edition, reason = None, "근거 불일치: 종목별 접수 일정"
                        break
                    row[key] = parsed
                    overrides[course, key] = url
        if edition is None:
            break
    return edition, reason


def public_snapshot(name, live, read=read_public):
    guide, notice = SOURCES[name]
    if not live:
        samples = json.loads((FIXTURE.parent / "public_sources.json").read_text())
        primary = json.loads((FIXTURE.parent / "tritrack.json").read_text())
        if name in primary:
            samples.update(zip((guide, notice), primary[name]))
        def read(url):
            if name == "고양특례시하프마라톤" and url == guide:
                raise HTTPError(url, 403, "", {}, None)
            if name == "경주벚꽃마라톤":
                if url == guide:
                    return (FIXTURE / "guide.html").read_text()
                if url == LIST:
                    return (FIXTURE / "list.html").read_text()
                if detail_number(url):
                    return (FIXTURE / f"notice-{detail_number(url)}.html").read_text()
            if url not in samples or samples[url] is None:
                raise OSError("fixture unavailable")
            return samples[url]
    sources = Sources(read)
    overrides = {}
    value_url = guide
    try:
        if name == "쉬엄쉬엄 한강 3종 축제":
            primary = [sources.optional(url).text for url in (guide, notice)]
            edition, rows, reason = festival(sources)
            announced = re.findall(r"제(\d+)회\s*쉬엄쉬엄 한강 3종 축제", " ".join(primary))
            if edition and any(int(n) > edition for n in announced):
                edition, rows, reason = None, {}, "근거 불일치: 새 회차와 과거 모집 자료"
            value_url = FESTIVAL
            overrides = {"registration_text": NEWS, "edition": NEWS}
        elif name == "고양특례시하프마라톤":
            try:
                edition, rows, reason = snapshot(name, True, sources.get)
            except HTTPError as exc:
                if exc.code != 403 or exc.url != guide:
                    raise
                product = sources.optional(PRODUCT).text
                title = re.search(r"(\d{4}) 고양특례시\s*하프마라톤", product)
                date = re.search(r"일정\s*(" + DATE + ")", product)
                if not title or title[1] != "2026" or not date or not timestamp(date[1]) or timestamp(date[1])[:4] != title[1]:
                    raise
                rows = {c: {"race":timestamp(date[1])} for c in re.findall(r"(하프|10K|5K)\s*-\s*\d+", product)}
                if not rows:
                    raise
                edition, reason, value_url = int(title[1]), "원요강 HTTP 403·공식 접수처 과거 회차·접수일 미공개", PRODUCT
        else:
            edition, rows, reason = snapshot(name, True, sources.get)
            if name == "서울하프마라톤" and rows:
                edition, reason = seoul_host(sources, guide, notice, edition, rows, reason, overrides)
            if name == "양평마라톤" and edition:
                edition, reason = yang_notices(sources, edition, rows, reason, overrides)
    except (OSError, ValueError, HTTPException, Pending) as exc:
        if isinstance(exc, ValueError):
            for check in sources.results.values():
                if check["status"] == "조회":
                    check["status"] = "추출 실패"
        exc.source_results = list(sources.results.values())
        raise
    if not rows and all(s["status"] != "조회" for s in sources.results.values()):
        exc = OSError("공식 출처 조회 실패")
        exc.source_results = list(sources.results.values())
        raise exc
    at = datetime.now(KST).isoformat()
    for course, row in rows.items():
        row["evidence"] = {field: {"url": overrides.get((course, field), overrides.get(field, value_url)), "at": at}
                           for field,value in row.items() if value is not None}
        if edition:
            row["evidence"]["edition"] = {"url": overrides.get("edition", value_url), "at": at}
        for field, proof in row["evidence"].items():
            source = sources.results.get(proof["url"])
            if source:
                proof["at"] = source["at"]
        row["evidence"]["course"] = {"url": value_url, "at": sources.results[value_url]["at"]}
    # Source failures remain visible even when the other official page supplies usable fields.
    if not rows and reason and not any(k in reason for k in ("불일치", "추출 실패", "미공개")):
        reason = "추출 실패: " + reason
    if "불일치" in reason:
        for status in sources.results.values():
            if status["status"] == "조회":
                status["comparison"] = "근거 불일치"
    return edition, rows, reason, list(sources.results.values())
