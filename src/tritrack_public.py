"""Reviewed public supplements. Never navigate to an arbitrary discovered URL."""
from datetime import datetime
from http.client import HTTPException
import json
import re
from urllib.error import HTTPError
from urllib.parse import urljoin

from .registration_dates import CONFLICT, YEAR_UNKNOWN, add_window, assessment, corroborate
from .race_fields import fill, gaps, listed_fields, scoped_fields
from .cherry_source import DATE, KST, LIST, Page, timestamp, detail_number
from .tritrack_sources import GuidePage, Pending, FIXTURE, SOURCES, read_public, snapshot

from .race_plans import BOARD, CLOSING, CLOSING_HREFS, FESTIVAL, NEWS, PLANS, PRODUCT, SEOUL, yang_detail


from .observability import source_request


class Sources:
    def __init__(self, reader, primary=(), plan=None):
        self.primary = primary
        self.plan = plan
        self.attempts = set()
        self.errors = {}
        self.reader = reader
        self.results = {}
        self.cache = {}

    def get(self, url):
        if self.plan and url not in self.primary:
            if url not in self.plan.urls and not (self.plan.detail and self.plan.detail(url)):
                raise ValueError("미승인 보완 주소")
            if url not in self.attempts and len(self.attempts) >= self.plan.limit:
                raise Pending("보완 조회 한도")
            self.attempts.add(url)
        if url in self.errors:
            raise self.errors[url]
        if url not in self.cache:
            status = {"url": url, "at": datetime.now(KST).isoformat(), "status": "조회"}
            self.results[url] = status
            try:
                with source_request("primary" if url in self.primary else "supplement"):
                    self.cache[url] = self.reader(url)
            except (OSError, HTTPException, ValueError) as exc:
                self.errors[url] = exc
                status["status"] = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else "조회 실패"
                exc.source_results = list(self.results.values())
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


def seoul_host(sources, guide, notice, edition, rows, reason, overrides, name="서울하프마라톤", host_url=SEOUL):
    host_page = sources.optional(host_url)
    host = host_page.text
    ident = re.search(r"대회명\s*(\d{4})\s*" + re.escape(name) + r"\s*일\s*시\s*(" + DATE + ")", host)
    if ident:
        number = int(ident[1])
        if edition and number < edition:
            return edition, reason
        # 261206TT001U_FIX01: 원요강의 지난 회차 탐색 링크를 현재 대회의 회차 표기로 사용하지 않는다.
        original = GuidePage(sources.get(guide)).text
        notice_page = Page(sources.get(notice))
        titles = [title for _, title in notice_page.links] or notice_page.parts
        marked = set(re.findall(r"(\d{4})\s*" + re.escape(name), original))
        newer = any(int(v) > number for title in titles for v in re.findall(r"(\d{4})\s*" + re.escape(name), title))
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
                and (name in original or edition == number or matching_context)):
            edition = number
            overrides["edition"] = host_url
            fill(edition, rows, scoped_fields(host, rows), host_url, overrides)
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
        fill(edition, rows, scoped_fields(body, rows), url, overrides)
        deadline = re.search(r"참가신청은\s*(\d+월\s*\d+일)\s*까지", body)
        if deadline:
            if any(row.get("general_close_text") not in (None, deadline[1]) for row in rows.values()):
                return None, "근거 불일치: 전체 마감 안내"
            for row in rows.values():
                row["general_close_text"] = deadline[1]
            overrides["general_close_text"] = url
    return edition, reason


def labelled_primary(name, guide_text, notice_text):
    """Institutional programme: accept only explicitly labelled identity, date and courses."""
    identity = re.search(r"대회명\s*[:：]?\s*(?:(\d{4})\s*|제(\d+)회\s*)" + re.escape(name)
                         + r"(?=\s|$)", guide_text)
    race = re.search(r"대회일시\s*[:：]?\s*(" + DATE + ")", guide_text)
    courses = re.search(r"참가부문\s*[:：]?\s*([^;|]+?)(?=\s+(?:참가비|접수기간)|[;|]|$)", guide_text)
    if not identity or not race or not courses or not timestamp(race[1]):
        return None, {}
    edition = int(identity[1] or identity[2])
    notices = re.findall((r"(\d{4})\s*" if identity[1] else r"제(\d+)회\s*") + re.escape(name), notice_text)
    if any(int(n) > edition for n in notices):
        return None, {}
    labels = [c.strip() for c in re.split(r"[,/·]", courses[1])]
    if not all(re.fullmatch(r"[가-힣A-Za-z0-9 ]{1,24}", c) for c in labels):
        return None, {}
    rows = {c: {"race": timestamp(race[1])} for c in labels}
    for (course, field), value in scoped_fields(guide_text, rows).items():
        rows[course][field] = value
    return edition, rows


def public_snapshot(name, live, read=read_public, *, fixture=FIXTURE):
    guide, notice = SOURCES[name]
    plan = PLANS[name]
    if not live:
        samples = json.loads((FIXTURE.parent / "public_sources.json").read_text())
        primary = json.loads((FIXTURE.parent / "tritrack.json").read_text())
        if name in primary:
            samples.update(zip((guide, notice), primary[name]))
        def read(url):
            if plan.kind == "product" and url == guide:
                raise HTTPError(url, 403, "", {}, None)
            if plan.detail is detail_number:
                if url == guide:
                    return (fixture / "guide.html").read_text()
                if url == LIST:
                    return (fixture / "list.html").read_text()
                if detail_number(url):
                    return (fixture / f"notice-{detail_number(url)}.html").read_text()
            if url not in samples or samples[url] is None:
                raise OSError("fixture unavailable")
            return samples[url]
    sources = Sources(read, (guide, notice, LIST) if plan.detail is detail_number else (guide, notice), plan)
    overrides = {}
    value_url = guide
    try:
        primary_edition, primary_rows = None, {}
        if plan.kind in ("festival", "product"):
            guide_text, notice_text = (sources.optional(url).text for url in (guide, notice))
            primary_edition, primary_rows = labelled_primary(name, guide_text, notice_text)
            if primary_rows:
                listed_fields(primary_edition, name, sources.optional(notice), primary_rows, notice, overrides)
        if primary_rows and not gaps(primary_edition, primary_rows):
            edition, rows, reason = primary_edition, primary_rows, ""
        elif plan.kind == "festival":
            edition, rows, reason = festival(sources)
            announced = re.findall(r"제(\d+)회\s*" + re.escape(name), guide_text + " " + notice_text)
            if edition and any(int(n) > edition for n in announced):
                edition, rows, reason = None, {}, "근거 불일치: 새 회차와 과거 모집 자료"
            value_url = FESTIVAL
            overrides = {"registration_text": NEWS, "edition": NEWS}
        elif plan.kind == "product":
            edition, rows, reason = primary_edition, primary_rows, "종목별 접수 정보 확인 필요"
            if not primary_rows and guide not in sources.errors:
                edition, rows, reason = snapshot(name, True, sources.get, plan.layout, overrides)
            if not rows or gaps(edition, rows):
                exc = sources.errors.get(guide)
                announcement = notice_text
                product = sources.optional(plan.urls[0]).text
                title = re.search(r"(\d{4}) 고양특례시\s*하프마라톤", product)
                date = re.search(r"일정\s*(" + DATE + ")", product)
                if not title or not date or not timestamp(date[1]) or timestamp(date[1])[:4] != title[1]:
                    if exc:
                        raise exc
                elif any(int(year) > int(title[1]) for year in re.findall(r"(\d{4}) 고양특례시\s*하프마라톤", announcement)):
                    edition, reason = None, "근거 불일치: 새 회차 공지"
                else:
                    rows = {c: {"race":timestamp(date[1])} for c in re.findall(r"(하프|10K|5K)\s*-\s*\d+", product)}
                    if not rows and exc:
                        raise exc
                    is_past = timestamp(date[1])[:10] < datetime.now(KST).date().isoformat()
                    reason = "공식 접수처 과거 회차·접수일 미공개" if is_past else "공식 접수처 회차·접수일 미공개"
                    edition, value_url = int(title[1]), PRODUCT
                    fill(edition, rows, scoped_fields(product, rows), PRODUCT, overrides)
        else:
            edition, rows, reason = snapshot(name, True, sources.get, plan.layout, overrides)
            if rows and plan.detail is not detail_number:
                primary_values = scoped_fields(Page(sources.get(guide)).text, rows)
                for (course, field), value in primary_values.items():
                    if rows[course].get(field) is None:
                        rows[course][field] = value
                official_name = "양평이봉주마라톤" if plan.layout == "양평마라톤" else name
                listed_fields(edition, official_name, sources.optional(notice), rows, notice, overrides)
            missing = gaps(edition, rows)
            if plan.kind == "host" and missing:
                edition, reason = seoul_host(sources, guide, notice, edition, rows, reason, overrides, name, plan.urls[0])
            if plan.layout == "양평마라톤" and missing and edition:
                edition, reason = yang_notices(sources, edition, rows, reason, overrides)
        if primary_rows and value_url != guide:
            supplemental = rows
            if edition == primary_edition and all(
                c in supplemental and primary_rows[c].get("race") == supplemental[c].get("race")
                for c in primary_rows
            ):
                values = {(c, k): value for c in primary_rows for k, value in supplemental[c].items()
                          if k in ("fee", "start", "close")}
                overrides = {}
                fill(primary_edition, primary_rows, values, value_url, overrides)
            elif plan.kind == "product" and edition and primary_edition > edition:
                overrides = {}
                reason = "종목별 접수 정보 확인 필요"
            else:
                overrides = {}
                reason = "근거 불일치: 기본 회차·일시·종목"
            edition, rows, value_url = primary_edition, primary_rows, guide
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
                           for field,value in row.items() if value is not None and field not in ("comparisons","field_status")}
        if edition:
            row["evidence"]["edition"] = {"url": overrides.get("edition", value_url), "at": at}
        for field, proof in row["evidence"].items():
            source = sources.results.get(proof["url"])
            if source:
                proof["at"] = source["at"]
            proof["reason"] = "보완 · 기본값 누락·무효 또는 회차 근거 확인" if proof["url"] in sources.attempts else "기본 요강"
        row["evidence"]["course"] = {"url": value_url, "at": sources.results[value_url]["at"]}
    # Source failures remain visible even when the other official page supplies usable fields.
    if any("근거 불일치" in row.get("field_status", {}).values() for row in rows.values()):
        reason = "종목별 보완 근거 불일치"
    unresolved = gaps(edition, rows)
    if unresolved:
        for course, fields in unresolved.items():
            row = rows[course]
            for field in fields:
                row.setdefault("field_status", {}).setdefault(field, "미공개" if row.get(field) == "미공개" else "확인 필요")
        reason = reason or "종목별 필수 정보 확인 필요"
    if not rows and reason and not any(k in reason for k in ("불일치", "추출 실패", "미공개")):
        reason = "추출 실패: " + reason
    if "불일치" in reason:
        for status in sources.results.values():
            if status["status"] == "조회":
                status["comparison"] = "근거 불일치"
    return edition, rows, reason, list(sources.results.values())


def generic_snapshot(name, pair, read):
    sources = Sources(read, pair)
    from .guide_table import EditionText, GuideTables, extract
    pages = {}
    for url in dict.fromkeys(pair):
        try:
            pages[url] = GuideTables(sources.get(url))
        except (OSError, HTTPException):
            continue
    # 261208TT001U_FIX03: 명명된 요강 본문의 행사와 공개 정밀도를 먼저 확인한다.
    from .official_event import extract as extract_event
    event = extract_event(name,sources,pair)
    if event:
        return event
    documents = [(url,page.text) for url,page in pages.items()]
    marker = r"(?:제\s*(\d+)\s*회\s*|(?<!\d)(\d{4})\s*)" + re.escape(name) + r"(?=$|[\s.,:;!?()\[\]·])"
    # 261207TT001U_FIX01: 회차 검증에는 출처별 제목·본문 구간을 사용해 인접 메타데이터 결합을 막는다.
    editions = [{int(a or b) for section in EditionText(sources.get(url)).sections
                 for a,b in re.findall(marker, section)} for url,_ in documents]
    candidates = []
    for index, (url, text) in enumerate(documents):
        edition, rows = extract(name,pages[url])
        if edition and rows and editions[index] == {edition}:
            candidates.append((url,edition,rows))
            continue
        edition, rows = labelled_primary(name, text, "")
        if (edition and editions[index] == {edition} and
                len(re.findall(r"대회일시\s*[:：]?\s*(" + DATE + ")", text)) == 1):
            candidates.append((url, edition, rows))
    checks = list(sources.results.values())
    if not candidates:
        if sources.errors:
            failure = next(iter(sources.errors.values()))
            failure.source_results = checks
            raise failure
        return None, {}, "추출 실패: 회차 확인 필요", checks
    primary, edition, rows = candidates[0]
    if (any(any(other > edition for other in numbers) for numbers in editions)
            or any(other != edition or {c:r["race"] for c,r in fields.items()} !=
                   {c:r["race"] for c,r in rows.items()} for _,other,fields in candidates[1:])):
        return None, {}, "근거 불일치", checks
    overrides = {}
    for (url,text), numbers in zip(documents, editions):
        if url != primary and numbers == {edition}:
            corroborate(rows, EditionText(sources.get(url)).sections, marker, edition, url)
            values = scoped_fields(text,rows)
            for candidate_url, _, other_rows in candidates[1:]:
                if url == candidate_url:
                    for course,other in other_rows.items():
                        for period in other.get("registration_dates",[]):
                            add_window(rows[course],dict(period,source=url))
                    values.update({(course,field):value for course,row in other_rows.items()
                                   for field,value in row.items() if field in ("fee","start","close")})
            for (course,field),value in values.items():
                if rows[course].get(field) is not None:
                    rows[course].setdefault("comparisons",{}).setdefault(field,[]).append(dict(url=url,value=value))
                    if rows[course][field] != value:
                        rows[course].setdefault("field_status",{})[field] = "근거 불일치"
            fill(edition, rows, {k:v for k,v in values.items() if rows[k[0]].get(k[1]) is None}, url, overrides)
    for course, row in rows.items():
        evidence = {}
        for field in ("edition", "course", *row):
            if field not in ("comparisons","field_status"):
                url = overrides.get((course,field),primary)
                evidence[field] = dict(url=url, at=sources.results[url]["at"])
        row["evidence"] = evidence
    reason = "공식 자료 확인 필요" if gaps(edition, rows) or any(r.get("field_status") for r in rows.values()) else ""
    if any("근거 불일치" in r.get("field_status",{}).values() for r in rows.values()):
        reason = "종목별 보완 근거 불일치"
    issues = set()
    for row in rows.values():
        for period in row.get("registration_dates", []):
            period.setdefault("source",primary)
        issue = assessment(row)
        if issue:
            issues.add(issue)
    if not reason or reason == "공식 자료 확인 필요":
        reason = next((v for v in (CONFLICT,"날짜 확인 필요","일반 신청기간 확인 필요",YEAR_UNKNOWN) if v in issues),reason)
    return edition, rows, reason, checks
