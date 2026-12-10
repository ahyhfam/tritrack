"""Course-scoped requirements shared by the public document adapters."""
from datetime import datetime
import re


def instant(value):
    try:
        result = datetime.fromisoformat(value)
        return result if result.tzinfo else None
    except (TypeError, ValueError):
        return None


def gaps(edition, rows):
    missing = {}
    for course, row in rows.items():
        fields = set()
        race, start, close = (instant(row.get(k)) for k in ("race", "start", "close"))
        if not race and not row.get("event_start"):
            fields.add("race")
        if not course or course in ("미공개", "본접수"):
            fields.add("course")
        if type(row.get("fee")) is not int or row["fee"] < 0:
            fields.add("fee")
        if not start or (race and start > race):
            fields.add("start")
        if row.get("close") != "선착순 마감" and (not close or (start and close < start) or (race and close > race)):
            fields.add("close")
        # 261207TT001U_FIX02: 달력 날짜 근거는 시각형 필드와 독립적으로 검증한다.
        if row.get("registration_dates"):
            from .registration_dates import assessment, YEAR_UNKNOWN
            if assessment(row) in ("", YEAR_UNKNOWN):
                for field in ("start","close"):
                    if row.get(field) is None:
                        fields.discard(field)
        # 261208TT001U_FIX03: 명시된 날짜형 접수값에는 가상의 시각을 요구하지 않는다.
        if row.get("core_guide"):
            from datetime import date
            for field in ("start","close"):
                try:
                    date.fromisoformat(row.get(field))
                except (ValueError,TypeError):
                    continue
                fields.discard(field)
        if not edition:
            fields.add("edition")
        if fields:
            missing[course] = fields
    return missing


def course_fees(text, rows):
    """Read only explicit course/price pairs; 0 means an explicitly free race."""
    prices = {}
    for course in rows:
        label = {"하프": r"(?:Half|하프)", "10K": r"10km?"}.get(course, re.escape(course))
        pairs = re.findall(r"(?<![\w])" + label + r"\s*(?:참가비\s*[:：]?|[:：])\s*"
                           r"(무료|미공개|(?:\d{1,3}(?:,\d{3})+|\d+)(?:만)?\s*원)(?![\w])", text, re.I)
        for block in re.finditer(r"참\s*가\s*비\s*[:：]?\s*((?:(?:Half|하프|10km?|5km?)\s*[:：]?\s*"
                                 r"(?:무료|미공개|[\d,]+만?\s*원)\s*[,/]?\s*)+)", text, re.I):
            pairs.extend(re.findall(label + r"\s*[:：]?\s*(무료|미공개|[\d,]+만?\s*원)", block[1], re.I))
        if len(set(pairs)) == 1:
            price = pairs[0].replace(" ", "").replace(",", "")
            if price in ("무료", "미공개"):
                prices[course] = 0 if price == "무료" else price
            else:
                prices[course] = int(price.removesuffix("원").removesuffix("만")) * (10000 if "만" in price else 1)
    return prices


def course_periods(text, rows):
    from .cherry_source import DATE, timestamp
    values = {}
    for course in rows:
        label = {"하프": r"(?:Half|하프)", "10K": r"10km?"}.get(course, re.escape(course))
        for field, word in (("start", "시작"), ("close", "마감")):
            matches = {m[1] for m in re.finditer(r"(?<![\w])" + label + r"\s*접수\s*" + word +
                                                r"\s*[:：]?\s*(" + DATE + r"|선착순 마감|미공개)", text, re.I)}
            if len(matches) == 1:
                value = matches.pop()
                values[course, field] = timestamp(value) or value
    return values


def scoped_fields(text, rows):
    values = course_periods(text, rows)
    values.update({(course, "fee"): fee for course, fee in course_fees(text, rows).items()})
    for course in rows:
        methods = set(re.findall(re.escape(course) + r"\s*접수\s*방식\s*[:：]?\s*(선착순|래플)",text,re.I))
        if len(methods) == 1:
            values[course,"registration_method"] = methods.pop()
    return values


def fill(edition, rows, candidates, url, overrides):
    missing = gaps(edition, rows)
    for (course, key), value in candidates.items():
        row = rows[course]
        if key not in missing.get(course, set()) and row.get(key) is not None:
            if row[key] != value and value != "미공개":
                row.setdefault("field_status", {})[key] = "근거 불일치"
            continue
        candidate = dict(row, **{key: value})
        if key not in gaps(edition, {course: candidate}).get(course, set()):
            row[key] = value
            overrides[course, key] = url
        elif value == "미공개":
            row.setdefault("field_status", {})[key] = "미공개"


def listed_fields(edition, name, listing, rows, url, overrides):
    """Use only a complete, edition- and course-specific statement on the registered list."""
    from urllib.parse import urljoin, urlsplit

    if not edition:
        return
    identity = rf"(?:제\s*{edition}\s*회\s*|{edition}\s+){re.escape(name)}(?:대회)?"
    from .cherry_source import DATE

    candidates = {}
    for href, title in listing.links:
        location = urlsplit(urljoin(url, href))
        if (location.scheme, location.netloc, location.path) != (urlsplit(url).scheme, urlsplit(url).netloc, urlsplit(url).path):
            continue
        pattern = (identity + r"\s+(.+?)\s+(?:참가비\s*[:：]?\s*(?:무료|[\d,]+원)"
                   + r"|접수\s*(?:시작|마감)\s*[:：]?\s*(?:" + DATE + r"|선착순 마감))")
        match = re.fullmatch(pattern, title.strip())
        if not match or match[1] not in rows:
            continue
        for key, value in scoped_fields(title, {match[1]: rows[match[1]]}).items():
            candidates.setdefault(key, set()).add(value)
    for key, values in candidates.items():
        if len(values) == 1:
            fill(edition, rows, {key: values.pop()}, url, overrides)
