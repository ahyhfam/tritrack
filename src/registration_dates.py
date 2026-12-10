"""Calendar-only application windows from a registered official guide."""

from datetime import date
import re

# 261207TT001U_FIX02: 날짜만 발표된 신청기간은 시각을 만들지 않고 양 끝의 정밀도를 보존한다.
DAY = re.compile(
    r"(?:(\d{4})\s*[.년-]\s*)?(\d{1,2})\s*[.월-]\s*(\d{1,2})[.일]?\s*(?:\(([월화수목금토일])\))?"
)
YEAR_UNKNOWN = "접수 연도 미확인"
CONFLICT = "접수기간 근거 불일치"


def window(raw, phase, audience, race):
    parts = re.split(r"\s*[~～]\s*", raw)
    if len(parts) != 2:
        return None
    matches = [DAY.fullmatch(part.strip()) for part in parts]
    if not all(matches):
        return None
    result = dict(raw=raw, phase=phase, audience=audience, time_precision="미공개", issue="")
    first = None
    for field, match in zip(("start", "close"), matches):
        year, month, day, weekday = match.groups()
        month, day = int(month), int(day)
        if field == "close" and not year and first:
            year = first.year + int(first.month == 12 and month == 1)
        result[field] = f"{month:02}-{day:02}"
        if year:
            result[field] = f"{int(year):04}-{month:02}-{day:02}"
        try:
            parsed = date(int(year) if year else 2000, month, day)
        except ValueError:
            result["issue"] = "날짜 확인 필요"
            continue
        if year:
            if (
                weekday
                and "월화수목금토일"[parsed.weekday()] != weekday
                or parsed > date.fromisoformat(race[:10])
                or first
                and parsed < first
            ):
                result["issue"] = "날짜 확인 필요"
            if field == "start":
                first = parsed
    if not result["issue"] and len(result["start"]) == len(result["close"]) == 5:
        if result["start"] > result["close"] and not (
            result["start"].startswith("12-") and result["close"].startswith("01-")
        ):
            result["issue"] = "날짜 확인 필요"
    result["precision"] = "date" if len(result["start"]) == len(result["close"]) == 10 else "month-day"
    return result


def add_window(row, period):
    if period is None:
        return
    windows = row.setdefault("registration_dates", [])
    if period not in windows:
        windows.append(period)
    raw = row.setdefault("registration_periods", [])
    if period["raw"] not in raw:
        raw.append(period["raw"])


def signature(period):
    return tuple(period[k] for k in ("phase", "audience", "start", "close"))


def assessment(row):
    windows = row.get("registration_dates", [])
    if not windows:
        return None
    observed = {}
    for period in windows:
        if period["issue"]:
            return period["issue"]
        scope = (period["phase"], period["audience"])
        value = (period["start"], period["close"])
        if observed.setdefault(scope, value) != value:
            return CONFLICT
        for field in ("start", "close"):
            stamp = row.get(field)
            if len(observed) == 1 and len(windows) == 1 and isinstance(stamp, str) and "T" in stamp:
                if not stamp[:10].endswith(period[field]):
                    return CONFLICT
    if not any(p["audience"] == "일반" for p in windows):
        return "일반 신청기간 확인 필요"
    if any(p["precision"] != "date" for p in windows):
        return YEAR_UNKNOWN
    return ""


def changed_confirmed_dates(db, target, edition, rows):
    """Keep a new observation separate if it would replace a confirmed calendar window."""
    import json

    if not edition:
        return False
    previous = db.execute(
        "SELECT details FROM editions WHERE target=? AND edition=?", (target, edition)
    ).fetchone()
    if not previous:
        return False
    old = json.loads(previous[0])
    for course in rows.keys() | old.keys():
        current, prior = rows.get(course, {}), old.get(course, {})
        before = {signature(p) for p in prior.get("registration_dates", [])}
        after = {signature(p) for p in current.get("registration_dates", [])}
        if before and before != after:
            windows = current.get("registration_dates", [])
            if (not windows or assessment(current) or any(p.get("year_source") for p in windows)
                    or {(p[0],p[1]) for p in before} != {(p[0],p[1]) for p in after}):
                return True
        if after:
            for field in ("start", "close"):
                if prior.get(field) and not current.get(field):
                    return True
    return False


# 261207TT001U_FIX02: 등록 공지 한 구간에서 같은 회차·차수·종목의 온전한 시작일을 확인한 때만 연도를 보완한다.
def corroborate(rows, sections, identity, edition, url):
    for course, row in rows.items():
        for period in row.get("registration_dates", []):
            if period["precision"] != "month-day" or period["issue"] or period["audience"] != "일반":
                continue
            pattern = (
                re.escape(period["phase"])
                + r"\s+"
                + re.escape(course.split("(")[0])
                + r"\s+(?:신청|접수)\s*시작(?:일)?\s*[:：]?\s*"
                + r"(\d{4})[.년-]\s*(\d{1,2})[.월-]\s*(\d{1,2})(?!\d)"
            )
            dates = {
                m.groups()
                for section in sections
                if {int(a or b) for a, b in re.findall(identity, section)} == {edition}
                for m in re.finditer(pattern, section)
            }
            if not dates:
                continue
            period["year_source"] = url
            if len(dates) != 1:
                period["issue"] = CONFLICT
                continue
            year, month, day = dates.pop()
            if period["start"] != f"{int(month):02}-{int(day):02}":
                period["issue"] = CONFLICT
                continue
            resolved = window(year + "." + period["raw"], period["phase"], period["audience"], row["race"])
            if resolved:
                period.update({k: resolved[k] for k in ("start", "close", "precision", "issue")})
