"""Read a named official guide and bind its public evidence to a registration-local event."""

from contextlib import closing
from datetime import date
from html.parser import HTMLParser
import re
import sqlite3

from .cherry_source import timestamp

DAY = r"(?<!\d)(\d{4})\s*[년./-]\s*(\d{1,2})\s*[월./-]\s*(\d{1,2})(?!\d)"


# 261208TT001U_FIX03: 요강 본문의 필드 경계를 유지하고 푸터·메뉴·숨은 텍스트를 제외한다.
class Body(HTMLParser):
    blocks = set("main article section div h1 h2 h3 h4 p dt dd li tr td th br".split())
    excluded = set("head header footer nav aside script style template".split())

    def __init__(self, html):
        super().__init__()
        self.parts = []
        self.skip = []
        self.feed(html)

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if (
            tag in self.excluded
            or (self.skip and tag == self.skip[-1])
            or (
                tag in self.blocks
                and (
                    attrs.get("role") in ("contentinfo", "navigation")
                    or re.search(
                        r"footer|gnb|copyright",
                        (attrs.get("id") or "") + " " + (attrs.get("class") or ""),
                        re.I,
                    )
                )
            )
        ):
            self.skip.append(tag)
        if tag in self.blocks and not self.skip:
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if self.skip:
            if tag == self.skip[-1]:
                self.skip.pop()
        elif tag in self.blocks:
            self.parts.append("\n")

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def days(text):
    try:
        return [
            date(int(y), int(m), int(d)).isoformat()
            for y, m, d in re.findall(DAY, text)
        ]
    except ValueError:
        return []


def guide(name, html):
    lines = [
        " ".join(line.split())
        for line in "".join(Body(html).parts).splitlines()
        if line.strip()
    ]
    title = re.compile(
        r"(?:대회명\s*[:：]?\s*)?(?:제\s*(\d+)\s*회\s*)?"
        + re.escape(name)
        + r"(?:\s+\(([^()]{1,40})\))?"
    )
    titles = [
        (i, title.fullmatch(line))
        for i, line in enumerate(lines)
        if title.fullmatch(line)
    ]
    if not titles or len({(m[1], m[2]) for _, m in titles}) != 1:
        return None
    i, m = titles[-1]
    lines = lines[i + 1 :]
    fields = {}
    labels = "변경 전 대회일|행사코드|대회일시|대회일자|대회일|접수기간|참가신청기간|접수시작|접수마감|참가종목|참가부문|집결시간|대회장소|집결장소|주소"
    for idx, line in enumerate(lines):
        if (
            re.match(r"^(?:대회명\s*[:：]|제\s*\d+\s*회\s+)", line)
            or re.search(r"copyright|이전 회차|지난 대회|개인정보처리", line, re.I)
            or (name in line and not title.fullmatch(line))
        ):
            break
        match = re.match(r"^(" + labels + r")\s*[:：]?\s*(.*)$", line)
        if match:
            key, value = match.groups()
            fields.setdefault(key, []).append(
                value or (lines[idx + 1] if idx + 1 < len(lines) else "")
            )
    if not any(k.startswith("대회일") for k in fields) and not (
        (m[1] or m[2] or fields.get("행사코드"))
        and "<table" not in html.lower()
        and any(k.startswith(("접수", "참가신청기간")) for k in fields)
    ):
        return None
    return (int(m[1]) if m[1] else None, m[2] or "", fields)


# 261208TT001U_FIX03: 대회일·공통 신청 시작·마감을 독립적으로 비교하고 공개된 정밀도를 보존한다.
def extract(name, sources, pair):
    found = []
    for url in dict.fromkeys(pair):
        if url in sources.cache and (page := guide(name, sources.cache[url])):
            found.append((url, *page))
    if not found:
        return None
    url, label, series, primary = found[0]
    code = primary.get("행사코드", [])
    if len(code) == 1 and re.fullmatch(r"[가-힣A-Za-z0-9_-]{1,64}", code[0]):
        series += "#" + code[0]
    observations = {k: [] for k in ("event_start", "start", "close")}
    courses = []
    for source, other, scope, fields in found:
        if (
            series.split("#")[0] != scope
            or (code and fields.get("행사코드", code) != code)
        ) or (label and other and label != other):
            continue
        for field, values in fields.items():
            for value in values:
                dates = days(value)
                if field.startswith("대회일"):
                    observations["event_start"].append(
                        (dates[0] if len(dates) == 1 else None, source)
                    )
                elif field in ("참가종목", "참가부문"):
                    if source == url:
                        courses.extend(
                            c.strip()
                            for c in re.split(r"[,·/]", value)
                            if re.fullmatch(r"[가-힣a-zA-Z0-9 ]{1,32}", c.strip())
                        )
                elif field in ("접수시작", "접수마감"):
                    observations["start" if field == "접수시작" else "close"].append(
                        (
                            timestamp(value) or dates[0] if len(dates) == 1 else None,
                            source,
                        )
                    )
                elif re.search(r"환불|결제", value):
                    continue
                elif re.search(r"~|～", value):
                    for key, part in zip(
                        ("start", "close"), re.split(r"[~～]", value, maxsplit=1)
                    ):
                        ds = days(part)
                        observations[key].append(
                            (timestamp(part) or ds[0] if len(ds) == 1 else None, source)
                        )
                elif re.search("까지|마감", value):
                    observations["close"].append(
                        (
                            timestamp(value) or dates[0] if len(dates) == 1 else None,
                            source,
                        )
                    )
    common = dict(
        display_edition=label,
        event_series=series,
        core_guide=True,
        evidence={},
        field_status={},
    )
    for field, labels in {"place": ("대회장소","집결장소"), "address": ("주소",), "meeting": ("집결시간",)}.items():
        values = {value for label in labels for value in primary.get(label, []) if value}
        if len(values) == 1:
            common[field] = values.pop()
    for value in primary.get("대회일시", []):
        time = re.search(r"((?:오전|오후)?\s*\d{1,2}(?:시(?:\s*\d{1,2}분)?|:\d{2}))\s*출발", value)
        if time:
            common["departure"] = time[1].strip()
    old_days = days(" ".join(primary.get("변경 전 대회일", [])))
    if len(old_days) == 1:
        common["previous_day"] = old_days[0]
    for key, items in observations.items():
        values = {v for v, _ in items}
        if len(values) == 1 and None not in values:
            common[key] = items[0][0]
        else:
            common["field_status"][key] = (
                "근거 불일치" if len(values) > 1 else "확인 필요"
            )
        origin = items[0][1] if items else url
        common["evidence"][key] = dict(url=origin, at=sources.results[origin]["at"])
        if len(values) > 1:
            common.setdefault("conflict_sources", {})[key] = [
                dict(value=v, url=u) for v, u in items
            ]
    if (
        common.get("start")
        and common.get("close")
        and common["start"][:10] > common["close"][:10]
    ):
        for key in ("start", "close"):
            common.pop(key)
            common["field_status"][key] = "날짜 순서 오류"
    rows = {"공통": common}
    for course in courses:
        rows[course] = {
            k: v
            for k, v in common.items()
            if k in ("event_start", "display_edition", "event_series", "core_guide")
        }
        rows[course]["evidence"] = {
            "event_start": common["evidence"]["event_start"],
            "course": dict(url=url, at=sources.results[url]["at"]),
        }
    return (
        label,
        rows,
        " · ".join(dict.fromkeys(common["field_status"].values())),
        list(sources.results.values()),
    )


# 261208TT001U_FIX03: 등록·원본·행사 구분명과 관측 근거로 내부 키를 재사용하고 모호한 일정 이동은 보류한다.
def bind_db(db, target, name, pair, row, legacy=(), write=True):
    label, series, day = (
        row["display_edition"],
        row["event_series"],
        row.get("event_start"),
    )
    if not db.execute(
        "SELECT 1 FROM targets WHERE id=? AND is_deleted='N' AND name=? AND guide=? AND notice=?",
        (target, name, *pair),
    ).fetchone():
        return None
    db.execute(
        """CREATE TABLE IF NOT EXISTS official_events(target,guide,notice,name,series,event_id INTEGER,
               label,day,PRIMARY KEY(target,event_id))"""
    )
    scope = (target, *pair, name, series)
    prior = db.execute(
        "SELECT event_id,label,day FROM official_events WHERE target=? AND guide=? AND notice=? AND name=? AND series=?",
        scope,
    ).fetchall()
    matches = [
        key
        for key, n, d in prior
        if (label and label == n)
        or ((day == d or row.get("previous_day") == d) and d and (not label or not n))
        or ("#" in series and (not label or not n or label == n))
    ]
    if len(matches) == 1:
        key = matches[0]
        if write:
            db.execute(
                "UPDATE official_events SET label=COALESCE(?,label),day=COALESCE(?,day) WHERE target=? AND event_id=?",
                (label, day, target, key),
            )
        return key
    if (
        matches
        or (prior and (not label or any(not n for _, n, _ in prior)))
        or (not day and not label and not series)
    ):
        return None
    migrated = [
        k
        for k, d in legacy
        if d
        and d in (day, row.get("previous_day"))
        and (not label or k in (label, int(d[:4])))
        and not db.execute(
            "SELECT 1 FROM official_events WHERE target=? AND event_id=?", (target, k)
        ).fetchone()
    ]
    if len(migrated) > 1:
        return None
    key = (
        migrated[0]
        if migrated
        else db.execute(
            "SELECT MAX(COALESCE(MAX(event_id),0),1000000)+1 FROM official_events WHERE target=?",
            (target,),
        ).fetchone()[0]
    )
    if write:
        db.execute(
            "INSERT INTO official_events VALUES(?,?,?,?,?,?,?,?)",
            (*scope, key, label, day),
        )
    return key


def bind(registry, target, name, pair, row, legacy, preview, *, revision=None):
    with closing(sqlite3.connect(registry)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if revision is not None and not db.execute("SELECT 1 FROM enrollment WHERE target=? AND revision=?", (target,revision)).fetchone():
            return None
        key = bind_db(db, target, name, pair, row, legacy, write=not preview)
        if preview:
            db.rollback()
        return key
