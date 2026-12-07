"""Read the public Gyeongju guide and edition-specific registration notices."""
import re
from datetime import datetime
from html.parser import HTMLParser
from urllib.parse import parse_qs, urljoin, urlsplit
from urllib.request import HTTPRedirectHandler, build_opener
from zoneinfo import ZoneInfo

KST = ZoneInfo("Asia/Seoul")
HOST = "www.cherrymarathon.co.kr"
GUIDE = f"https://{HOST}/info/index01.php"
LIST = f"https://{HOST}/community/index01.php"
COURSES = ("하프", "10K", "5K")
DATE = r"(\d{4})년\s*(\d{1,2})월\s*(\d{1,2})일\s*(?:\([월화수목금토일]\))?\s*(오전|오후)?\s*(\d{1,2})(?::(\d{2})|시(?:\s*(\d{1,2})분)?)"
COURSE = r"(하프|10km?|5km?)"
EDITION = r"제\s*(\d+)\s*회\s*경주벚꽃마라톤(?:대회)?"
LABELS = ["대회명", "대회 일시", "출발 장소", "참가 대상", "접수 일정", "참가비", "주최", "주관"]


class Page(HTMLParser):
    def __init__(self, html):
        super().__init__()
        self.parts = []
        self.links = []
        self.anchor = None
        self.hidden = False
        self.feed(html)
        self.close()
        self.text = " ".join(" ".join(self.parts).split())

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style"):
            self.hidden = True
        if tag == "a":
            self.anchor = (dict(attrs).get("href") or "", [])

    def handle_endtag(self, tag):
        if tag in ("script", "style"):
            self.hidden = False
        if tag == "a" and self.anchor:
            href, parts = self.anchor
            self.links.append((href, " ".join(parts)))
            self.anchor = None

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)
            if self.anchor:
                self.anchor[1].append(data)


def detail_number(url):
    p = urlsplit(url)
    q = parse_qs(p.query, keep_blank_values=True)
    if (p.scheme == "https" and p.netloc == HOST and p.path == "/community/index01.php"
            and q.get("abmode") == ["view"] and q.get("code") == ["B5"]
            and q.get("group", ["basic"]) == ["basic"]
            and set(q) <= {"abmode", "code", "group", "no", "sno", "bsort", "bfsort", "category"}
            and len(q.get("no", [])) == 1 and re.fullmatch(r"[0-9]+", q["no"][0])):
        return q["no"][0]
    return None


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def fetch(url):
    if url not in (GUIDE, LIST) and not detail_number(url):
        raise ValueError("허용되지 않은 원문")
    with build_opener(NoRedirect()).open(url, timeout=8) as response:
        body = response.read(2_000_001)
        if len(body) > 2_000_000:
            raise ValueError("페이지 크기 초과")
        return body.decode(response.headers.get_content_charset() or "utf-8")


def timestamp(text):
    m = re.search(DATE, text)
    if not m:
        return None
    year, month, day, period, hour, minute, korean_minute = m.groups()
    hour = int(hour)
    if period:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if period == "오후" else 0)
    try:
        return datetime(int(year), int(month), int(day), hour, int(minute or korean_minute or 0),
                        tzinfo=KST).isoformat()
    except ValueError:
        return None


def field(text, label):
    m = re.search(re.escape(label) + r"\s*(.*?)(?=(?:" + "|".join(LABELS) + r")|$)", text)
    return m[1].strip(" :") if m else ""


def course_name(raw):
    return raw.upper().removesuffix("M")


def read_guide(html):
    text = Page(html).text
    if "대회 요강" in text and "등록된 대회가 없습니다" in text and "대회명" not in text:
        return None
    if sum(label in text for label in LABELS) < 2:
        raise ValueError("대회요강 구조 변경")
    name = field(text, "대회명")
    identity = re.fullmatch(EDITION, name)
    schedule = field(text, "접수 일정")
    fees = field(text, "참가비")
    close = re.search(DATE + r"\s*까지", schedule)
    rows = {}
    for course in COURSES:
        start = re.search(re.escape(course) + r"(?:m)?\s*:\s*(" + DATE + ")", schedule, re.I)
        amounts = [int(amount.replace(",", "")) for group, amount in
                   re.findall(r"((?:(?:하프|10km?|5km?)(?:\s*,\s*)?)+)\s*[-:]\s*([\d,]+)원", fees, re.I)
                   if course in [course_name(c) for c in re.findall(COURSE, group, re.I)]]
        rows[course] = dict(name=name, race=timestamp(field(text, "대회 일시")),
                            place=field(text, "출발 장소"), start=timestamp(start[1]) if start else None,
                            close=timestamp(close[0]) if close else None, fee=amounts[0] if len(amounts)==1 else None)
    return int(identity[1]) if identity else None, rows


def collect(load, notice_terms="접수|참가비", gaps_only=False, overrides=None):
    guide = read_guide(load(GUIDE))
    if guide is None:
        return None, {}, {}
    edition, rows = guide
    issues = {c: [] for c in COURSES}
    listing = Page(load(LIST))
    if gaps_only and overrides is not None:
        from .race_fields import listed_fields
        listed_fields(edition, "경주벚꽃마라톤", listing, rows, LIST, overrides)
    for c, row in rows.items():
        missing = [k for k, v in row.items() if v is None or v == ""]
        if missing or edition is None:
            issues[c].append((GUIDE, "필수 값 누락 또는 형식 오류: " + ", ".join(missing or ["edition"])))
        elif not row["start"] <= row["close"] <= row["race"]:
            issues[c].append((GUIDE, "접수·대회 일시 순서 오류"))
    count = re.search(r"총\s*([0-9,]+)\s*건", listing.text)
    has_detail = any(detail_number(urljoin(LIST, href)) for href, _ in listing.links)
    if "공지사항" not in listing.text or (not has_detail and (not count or count[1] != "0")):
        raise ValueError("공지 목록 구조 변경")
    if gaps_only and edition and any(int(m[1]) > edition for _,title in listing.links if (m := re.search(EDITION,title))):
        return None, rows, {c:[(LIST,"회차 확인 필요")] for c in rows}
    relevant = {}
    for href, title in listing.links:
        m = re.search(EDITION, title)
        if m and int(m[1]) == edition and re.search(notice_terms, title):
            url = urljoin(LIST, href)
            if not detail_number(url):
                raise ValueError("공지 상세 링크 형식 변경")
            relevant[url] = title.strip()
    if gaps_only:
        from .race_fields import gaps
        if not gaps(edition, rows):
            # A current amendment or reopened registration makes the original schedule unconfirmed.
            relevant = {url: title for url, title in relevant.items() if re.search("변경|정정|재접수|추가", title)}
    for url in relevant:
        text = Page(load(url)).text
        title = " ".join(relevant[url].split())
        # Board category and view counter differ between list and detail pages.
        headline = re.search(EDITION + r".*?(?:안내|변경|공지|마감|일정)", title)
        if not headline or headline[0] not in text:
            raise ValueError("공지 상세 제목 또는 회차 불일치")
        body = text.split(headline[0], 1)[1].split("연관링크")[0]
        if gaps_only and overrides is not None:
            from .race_fields import fill, scoped_fields
            additions = {key:value for key,value in scoped_fields(body, rows).items() if rows[key[0]].get(key[1]) is None}
            fill(edition, rows, additions, url, overrides)
            for course, row in rows.items():
                if all(v is not None and v != "" for v in row.values()) and edition is not None:
                    issues[course] = [(u, r) for u, r in issues[course] if not r.startswith("필수 값 누락")]
        check_notice(body, rows, issues, url, capture=gaps_only)
    return edition, rows, issues


# 261205TT003C_FIX01: 항목 경계를 먼저 나누어 한 값의 인식이 다른 항목의 누락을 가리지 않게 한다.
COURSE_TOKEN = r"(?:하프|10km?|5km?)"
NOTICE_FIELD = re.compile(
    rf"(?:(?P<courses>(?<![0-9a-z]){COURSE_TOKEN}(?:\s*[,·/]\s*{COURSE_TOKEN})*)"
    r"(?:\s*전용)?|(?P<common>(?:전\s*종목\s*)?공통|전\s*종목))?\s*[:：]?\s*"
    r"(?:(?P<start>접수\s*(?:시작|일정))|(?P<close>(?:접수\s*)?마감)|(?P<fee>참가비)"
    r"|(?P<price_only>[-:：](?=\s*[\d,]+\s*원)))", re.I
)
PRICE = re.compile(r"(?:\d{1,3}(?:,\d{3})+|\d+)\s*원")


def check_notice(body, rows, issues, url, capture=False):
    fields = list(NOTICE_FIELD.finditer(body))
    if not fields:
        raise ValueError("공지 상세 일정 구조 변경")
    for i, field_match in enumerate(fields):
        # 261205TT003C_FIX01: 명시한 종목 또는 공통 범위만 비교하고 범위 불명은 저장 전에 차단한다.
        if field_match["courses"]:
            courses = [course_name(raw) for raw in re.findall(COURSE_TOKEN, field_match["courses"], re.I)]
        elif field_match["common"]:
            courses = COURSES
        else:
            raise ValueError("공지 항목의 적용 종목 불명: " + field_match[0].strip())

        # 261205TT003C_FIX01: 구분 기호 없는 참가비도 읽고 값이 불명확하면 해당 종목만 보류한다.
        end = fields[i+1].start() if i+1 < len(fields) else len(body)
        segment = body[field_match.end():end].lstrip(" ：:-")
        if field_match["fee"] or field_match["price_only"]:
            price = PRICE.match(segment)
            value = int(price[0].removesuffix("원").strip().replace(",", "")) if price else None
            key = "fee"
        else:
            value = timestamp(segment) if re.match(DATE, segment) else None
            key = "close" if field_match["close"] else "start"
        for course in courses:
            if capture:
                rows[course].setdefault("comparisons", {}).setdefault(key, []).append(dict(value=value,url=url))
            compare(issues, rows, course, key, value, url)


def compare(issues, rows, course, field_name, value, url):
    if value is None or value != rows[course][field_name]:
        issues[course].append((url, f"{field_name} 확인: 요강 {rows[course][field_name]}, 공지 {value}"))
