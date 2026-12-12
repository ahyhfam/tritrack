"""Extract explicitly labelled cells from a single edition's guide."""

import re
from html.parser import HTMLParser

from .cherry_source import DATE, timestamp
from .official_event import collect_course_prices, course_list
from .registration_dates import add_window, window
from .tritrack_sources import GuidePage


# 261207TT001U_FIX01: 회차는 제목·본문 한 구간에서만 읽고 표의 조회수·작성자·메뉴는 제외한다.
class EditionText(HTMLParser):
    blocks = {"article", "section", "p", "div", "li", "dt", "dd", "h1", "h2", "h3", "h4", "h5", "h6", "br"}
    excluded = {"nav", "header", "footer", "aside", "script", "style", "select"}

    def __init__(self, html):
        super().__init__()
        self.sections = []
        self.parts = []
        self.skip = []
        self.content = []
        self.in_table = False
        self.columns = set()
        self.row = []
        self.cell = None
        self.feed(html)
        self.close()
        self.flush()

    def flush(self):
        if self.parts:
            self.sections.append(" ".join(self.parts))
            self.parts.clear()

    def handle_starttag(self, tag, attrs):
        if (
            tag in self.excluded
            or dict(attrs).get("role") == "navigation"
            or (self.skip and tag == self.skip[-1])
        ):
            self.flush()
            self.skip.append(tag)
        if self.skip:
            return
        if tag == "table":
            self.flush()
            self.in_table = True
            self.columns = set()
        elif self.in_table:
            if tag == "tr":
                self.row = []
            elif tag in ("th", "td"):
                self.cell = []
                self.row.append((tag, self.cell))
        elif tag in self.blocks:
            self.flush()
            classes = set((dict(attrs).get("class") or "").split())
            if tag in {"article", "p", "h1", "h2", "h3", "h4", "h5", "h6", "dt", "dd"} or classes & {
                "title",
                "subject",
                "content",
                "본문",
                "제목",
            }:
                self.content.append(tag)
            elif tag in self.content:
                self.content.append(tag)

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
            return
        if tag == "table":
            self.in_table = False
            self.cell = None
        elif self.in_table:
            if tag in ("th", "td"):
                self.cell = None
            elif tag == "tr":
                cells = [" ".join(" ".join(parts).split()) for _, parts in self.row]
                labels = {"제목", "글제목", "게시글 제목", "내용", "본문", "대회명"}
                if self.row and all(kind == "th" for kind, _ in self.row):
                    self.columns = {i for i, label in enumerate(cells) if label in labels}
                elif len(cells) == 2 and cells[0] in labels:
                    self.sections.append(cells[1])
                else:
                    self.sections.extend(cells[i] for i in sorted(self.columns) if i < len(cells))
        elif tag in self.blocks:
            self.flush()
            if self.content and tag == self.content[-1]:
                self.content.pop()

    def handle_data(self, data):
        if not self.skip:
            if self.cell is not None:
                self.cell.append(data)
            elif not self.in_table and self.content:
                self.parts.append(data)
            elif not self.in_table and re.match(r"\s*대회명\s*[:：]?\s*(?:제\s*\d+\s*회|\d{4})", data):
                self.sections.append(data)


class GuideTables(GuidePage):
    def __init__(self, html):
        self.headings = []
        self.heading = None
        self.tables = []
        self.rowspans = {}
        self.table = self.row = self.cell = None
        super().__init__(html)

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if tag in ("h1", "h2", "h3", "h4"):
            self.heading = []
            self.headings.append(self.heading)
        if tag == "table":
            self.table = []
            self.tables.append(self.table)
        elif tag == "tr" and self.table is not None:
            self.row = []
            self.table.append(self.row)
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
            self.row.append(self.cell)
            span = dict(attrs).get("rowspan", "1") or "1"
            self.rowspans[id(self.cell)] = int(span) if re.fullmatch(r"[0-9]{1,4}", span) else 1

    def handle_endtag(self, tag):
        super().handle_endtag(tag)
        if tag in ("h1", "h2", "h3", "h4"):
            self.heading = None
        if tag in ("td", "th", "tr", "table"):
            self.cell = None
        if tag in ("tr", "table"):
            self.row = None
        if tag == "table":
            self.table = None

    def handle_data(self, data):
        super().handle_data(data)
        if self.heading is not None and not self.hidden and self.anchor is None:
            self.heading.append(data)
        if self.cell is not None and not self.hidden and self.anchor is None:
            self.cell.append(data)


def extract(name, page):
    tables = [[[" ".join(" ".join(cell).split()) for cell in row] for row in table] for table in page.tables]
    pairs = [(r[0], r[1]) for t in tables for r in t if len(r) == 2]
    editions = {
        int(m[1] or m[2])
        for key, value in pairs
        if key == "대회명"
        and (m := re.fullmatch(r"(?:제\s*(\d+)\s*회\s*|(\d{4})\s*)" + re.escape(name), value))
    }
    races = {timestamp(v) for k, v in pairs if re.fullmatch(r"(?:대회\s*)?일시(?:\s*/\s*장소)?", k)}
    for heading in page.headings:
        match = re.fullmatch(
            r"(\d{4})\s*" + re.escape(name) + r"(?:\s+마스터즈)?", " ".join(" ".join(heading).split())
        )
        if match:
            editions.add(int(match[1]))
    for match in re.finditer(
        r"일시\s*/\s*장소\s*[:：]?\s*(\d{4})\.\s*(\d{1,2})\.\s*(\d{1,2})\.?\s*(?:\([월화수목금토일]\))?\s*(\d{1,2}):(\d{2})",
        page.text,
    ):
        y, m, d, h, minute = match.groups()
        races.add(timestamp(f"{y}년 {m}월 {d}일 {h}:{minute}"))
    if len(editions) != 1 or len(races) != 1 or None in races:
        return None, {}
    race = races.pop()
    rows = {}
    for table in tables:
        for grid in (table, list(zip(*table)) if table and len({len(r) for r in table}) == 1 else []):
            for offset, head in enumerate(grid):
                if "종목" not in head or not {"참가비", "접수기간"}.intersection(head):
                    continue
                for cells in grid[offset + 1 :]:
                    if len(cells) != len(head):
                        continue
                    data = dict(zip(head, cells))
                    course = data["종목"]
                    if not re.fullmatch(
                        r"(?:하프|풀|풀코스|하프코스|풀코스\(42\.195km\)|건강달리기|마스터즈|\d+(?:\.\d+)?\s*[kK](?:[mM])?)",
                        course,
                    ):
                        continue
                    row = {"race": race}
                    fee = re.fullmatch(r"(무료|(?:\d+|\d{1,3}(?:,\d{3})+)\s*원)", data.get("참가비", ""))
                    if fee:
                        row["fee"] = 0 if fee[1] == "무료" else int(fee[1].rstrip("원 ").replace(",", ""))
                    dates = re.fullmatch("(" + DATE + r")\s*[~～]\s*(" + DATE + ")", data.get("접수기간", ""))
                    if dates:
                        row.update(start=timestamp(dates[1]), close=timestamp(dates[9]))
                    elif "접수기간" in data:
                        add_window(row, window(data["접수기간"], "일반", "일반", race))
                    if course in rows and rows[course] != row:
                        return None, {}
                    rows[course] = row
    if not rows:
        for course in course_list([value for key, value in pairs if key == "대회종목"]):
            rows[course] = {"race": race}
    # Keep explicit per-course table prices ahead of a grouped price in a labelled cell.
    for course, prices in collect_course_prices([v for k, v in pairs if k == "참가비"], rows).items():
        row = rows[course]
        if "fee" in row:
            prices["individual"].add(row["fee"])
        candidates = prices["individual"] or prices["group"]
        if len(candidates) == 1:
            row["fee"] = next(iter(candidates))
        else:
            row.pop("fee", None)
            row.setdefault("field_status", {})["fee"] = "근거 불일치"
    # 261207TT001U_FIX02: 병합 셀이 지정한 행에만 차수를 상속하고 신청 대상과 결제 행을 분리한다.
    for table, original in zip(tables, page.tables):
        if not table or table[0] != ["구분", "기간", "내용"]:
            continue
        phase, remaining = "", 0
        for cells, elements in zip(table[1:], original[1:]):
            if len(cells) == 3:
                phase = cells[0]
                remaining = page.rowspans[id(elements[0])] - 1
            elif len(cells) == 2 and remaining > 0:
                remaining -= 1
            else:
                phase, remaining = "", 0
                continue
            raw, description = cells[-2:]
            if not phase or not description.endswith(" 신청") or re.search("결제|환불", description):
                continue
            subject = description.removesuffix(" 신청")
            labels = re.split(r"\s*(?:및|[,/·])\s*", subject)
            audience = "일반"
            for qualifier in ("사전", "단체", "추가"):
                if qualifier in subject or qualifier in phase:
                    audience = qualifier
                    labels = [re.sub(r"\s*" + qualifier + r"(?:접수)?\s*", "", v) for v in labels]
                    break
            for course, row in rows.items():
                if course.split("(")[0] in labels:
                    add_window(row, window(raw, phase, audience, race))
    return editions.pop(), rows
