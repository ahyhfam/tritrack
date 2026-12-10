"""Optional caption-only collection via Meta Business Discovery."""

import calendar
from datetime import datetime
from http.client import HTTPException
import json
import os
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import build_opener, Request

from .cherry_source import KST, NoRedirect
from .edition_state import past_day
from .race_fields import scoped_fields


# 261208TT001U_FIX01: TriTrack 전문 계정의 Facebook Login 자격 하나로 등록 프로필을 조회한다.
class DiscoveryError(ValueError):
    """Only sanitized, actionable states may leave the adapter."""


def account_settings():
    token = os.environ.get("TRITRACK_META_USER_TOKEN", "")
    account_id = os.environ.get("TRITRACK_META_IG_USER_ID", "")
    version = os.environ.get("TRITRACK_META_VERSION", "")
    if not (
        token
        and re.fullmatch(r"[!-~]+", token)
        and re.fullmatch(r"[0-9]+", account_id)
        and re.fullmatch(r"v[0-9]+\.0", version)
    ):
        raise DiscoveryError("공식 API 자격 미설정")
    return version, account_id, token


def profile_status(profile):
    try:
        account_settings()
    except DiscoveryError as exc:
        return str(exc)
    return "인스타그램 조회 대기"


def error_status(status, error):
    code = error.get("code")
    if status == 429 or code in (4, 17, 32, 613):
        return "공식 API 요청 한도 · 재시도"
    if status >= 500 or error.get("is_transient") is True:
        return "공식 API 조회 재시도"
    if status in (401, 403) or code in (10, 190, 200):
        return "공식 API 권한 필요"
    if code == 110 or (code == 100 and error.get("error_subcode") == 2207013):
        return "인스타그램 대상 계정 조회 불가"
    return "공식 API 조회 재시도"


# 261208TT001U_FIX01: 중첩 media의 after 커서만 사용하며 토큰과 응답 URL은 전달하거나 저장하지 않는다.
def media_page(profile, since, until, after, limit):
    version, account_id, token = account_settings()
    match = re.fullmatch(r"https://www\.instagram\.com/([a-z0-9._]{1,30})", profile)
    if not match or not 1 <= limit <= 30:
        raise ValueError("등록 프로필 확인 필요")
    username = match[1]
    edge = f"media.limit({limit})"
    if after is not None:
        if not isinstance(after, str) or not re.fullmatch(
            r"[A-Za-z0-9_+/=-]{1,4096}", after
        ):
            raise ValueError("API 커서 형식")
        edge += f".after({after})"
    fields = f"business_discovery.username({username}){{username,{edge}{{id,caption,timestamp,permalink}}}}"
    url = f"https://graph.facebook.com/{version}/{account_id}?" + urlencode(
        {"fields": fields}
    )
    request = Request(url, headers={"Authorization": "Bearer " + token})
    try:
        with build_opener(NoRedirect()).open(request, timeout=8) as response:
            data = json.loads(response.read(1_000_000))
    except HTTPError as exc:
        with exc:
            try:
                error = json.loads(exc.read(65536)).get("error", {})
            except (ValueError, AttributeError):
                error = {}
        raise DiscoveryError(
            error_status(exc.code, error if isinstance(error, dict) else {})
        ) from None
    if "error" in data:
        raise DiscoveryError(error_status(200, data["error"]))
    if "business_discovery" in data and data["business_discovery"] is None:
        raise DiscoveryError("인스타그램 대상 계정 조회 불가")
    account = data["business_discovery"]
    if account["username"].lower() != username:
        raise ValueError("API 대상 불일치")
    media = account["media"]
    posts = media["data"]
    if not isinstance(posts, list):
        raise ValueError("API 응답 형식")
    paging = media.get("paging", {})
    cursor = paging.get("cursors", {}).get("after")
    if (paging and not cursor) or (
        cursor and not re.fullmatch(r"[A-Za-z0-9_+/=-]{1,4096}", cursor)
    ):
        raise ValueError("API 페이지 형식")
    for post in posts:
        if (
            not isinstance(post.get("id"), str)
            or not post["id"]
            or not datetime.fromisoformat(post["timestamp"]).tzinfo
        ):
            raise ValueError("API 게시물 형식")
    return [dict(post, username=username) for post in posts], cursor


# 261208TT001U_FIX02: 현재 대회가 본문에 단순 언급된 다른 공지를 배제하고 제목의 대회·회차를 확인한다.
def caption_identity(post, name, profile):
    caption = (post.get("caption") or "").strip()
    if post.get("username", "").lower() != profile.rsplit("/", 1)[1] or not caption:
        return None
    if re.search("후기|예고|예정|추후", caption) or not re.fullmatch(
        r"https://(?:www\.)?instagram\.com/(?:p|reel)/[A-Za-z0-9_-]+/?",
        post.get("permalink", ""),
    ):
        return None
    marker = r"(?:제\s*(\d+)\s*회|(\d{4})년?)\s*" + re.escape(name) + r"(?=\W|$)"
    title = caption.splitlines()[0].lstrip(" [【#")
    match = re.match(marker, title)
    if not match or len(set(re.findall(marker, caption))) != 1:
        return None
    return int(match[1] or match[2])


def announcement(post, name, profile, at):
    edition = caption_identity(post, name, profile)
    if not edition:
        return
    caption = post["caption"]
    url = post["permalink"]
    dates = re.findall(
        r"(?:대회일시|대회일자|대회일)\s*[:：]?\s*(\d{4})[년./-]\s*(\d{1,2})[월./-]\s*(\d{1,2})(?:일|\b)",
        caption,
    )
    if len(set(dates)) != 1:
        return
    try:
        day = datetime(*map(int, dates[0]), tzinfo=KST).date().isoformat()
    except ValueError:
        return
    if 1900 <= edition <= 2199 and str(edition) != day[:4]:
        return
    labels = re.findall(r"(?<!\w)(하프|10K|5K)(?!\w)", caption, re.I)
    # 261208TT001U_FIX02: 게시물에서 명시한 참가 종목은 일반 수집 대상에도 그대로 적용한다.
    labels = [label.upper() for label in labels]
    divisions = re.search(r"(?m)^\s*(?:참가부문|종목)\s*[:：]\s*([^\n]+)$", caption)
    if divisions:
        declared = [c.strip() for c in re.split(r"[,/·]", divisions[1])]
        if all(re.fullmatch(r"[가-힣A-Za-z0-9 ()]{1,32}", c) for c in declared):
            labels = declared
    rows = {c: {"event_start": day} for c in labels or ["대회"]}
    for (course, field), value in scoped_fields(caption, rows).items():
        rows[course][field] = value
    for row in rows.values():
        row["evidence"] = {k: dict(url=url, at=at) for k in (*row, "course", "edition")}
    return edition, rows


def collect(
    db,
    target,
    name,
    profile,
    stored,
    sufficient,
    at,
    fetch=media_page,
    web_edition=None,
):
    db.execute(
        """CREATE TABLE IF NOT EXISTS ig_scan(target,profile,completed,lo,hi,cursor,initial_scan,
               remaining,status,PRIMARY KEY(target,profile))"""
    )
    db.execute(
        """CREATE TABLE IF NOT EXISTS ig_posts(target,profile,id,posted,notice,PRIMARY KEY(target,profile,id))"""
    )
    # 261208TT001U_FIX01: 이전 API의 미완료 커서는 새 edge에서 재사용할 수 없어 동일 기간의 처음부터 읽는다.
    if "bounded_at" not in {col[1] for col in db.execute("PRAGMA table_info(ig_scan)")}:
        db.execute("ALTER TABLE ig_scan ADD COLUMN bounded_at INTEGER")
        db.execute("UPDATE ig_scan SET cursor=NULL,remaining=30 WHERE hi IS NOT NULL")
    if "ready" not in {col[1] for col in db.execute("PRAGMA table_info(ig_posts)")}:
        db.execute("ALTER TABLE ig_posts ADD COLUMN ready INTEGER NOT NULL DEFAULT 1")
    # 261208TT001U_FIX02: 접수 공지는 대회일을 반복하지 않아도 동일 회차의 필드 근거로 재사용한다.
    db.execute(
        """CREATE TABLE IF NOT EXISTS ig_field_posts(target,profile,id,edition,caption,url,
               PRIMARY KEY(target,profile,id))"""
    )
    key = target, profile
    row = db.execute(
        "SELECT completed,lo,hi,cursor,initial_scan,remaining,bounded_at FROM ig_scan WHERE target=? AND profile=?",
        key,
    ).fetchone()
    if not stored and sufficient and not row:
        return
    now = datetime.fromisoformat(at).astimezone(KST)
    completed, lo, hi, cursor, initial, remaining, bounded_at = row or (
        None,
        None,
        None,
        None,
        None,
        None,
        None,
    )
    if hi is None:
        initial = completed is None and bounded_at is None and not stored
        start = (
            now.replace(
                year=now.year - 1,
                day=min(now.day, calendar.monthrange(now.year - 1, now.month)[1]),
            )
            if initial
            else now.replace(hour=0, minute=0, second=0, microsecond=0)
        )
        lo, hi, remaining = (
            (
                completed
                if completed is not None
                else bounded_at if bounded_at is not None else int(start.timestamp())
            ),
            int(now.timestamp()),
            30,
        )
    status = "미처리 구간 있음"
    try:
        posts, following = fetch(profile, lo, hi, cursor, min(remaining, 30))
        if not isinstance(posts, list) or len(posts) > min(remaining, 30):
            raise ValueError("API 응답 형식")
        if following is not None and (
            not isinstance(following, str) or not following or following == cursor
        ):
            raise ValueError("API 페이지 형식")
        # 261208TT001U_FIX01: 페이지 간 정렬을 가정하지 않고 조회 범위는 게시 시각으로 판정한다.
        for post in sorted(
            posts,
            key=lambda p: datetime.fromisoformat(p["timestamp"]).timestamp(),
            reverse=True,
        ):
            posted = int(datetime.fromisoformat(post["timestamp"]).timestamp())
            if not lo <= posted <= hi:
                continue
            if db.execute(
                "SELECT 1 FROM ig_posts WHERE target=? AND profile=? AND id=?",
                (*key, post["id"]),
            ).fetchone():
                continue
            notice = announcement(post, name, profile, at)
            db.execute(
                "INSERT INTO ig_posts VALUES(?,?,?,?,?,0)",
                (*key, post["id"], posted, json.dumps(notice) if notice else None),
            )
            identity = caption_identity(post, name, profile)
            if identity:
                db.execute(
                    "INSERT OR IGNORE INTO ig_field_posts VALUES(?,?,?,?,?,?)",
                    (*key, post["id"], identity, post["caption"], post["permalink"]),
                )
            if initial and notice and following is None and not web_edition:
                break
        remaining = remaining - len(posts) if initial else 30
        if not following or (initial and remaining <= 0):
            db.execute(
                "UPDATE ig_posts SET ready=1 WHERE target=? AND profile=? AND ready=0",
                key,
            )
        if not following:
            completed, lo, hi, cursor = hi, None, None, None
            status = (
                "조회 완료" if bounded_at is None else "신규 조회 완료 · 최초 30건 한도"
            )
        elif initial and remaining <= 0:
            bounded_at, lo, hi, cursor = hi, None, None, None
            status = "최초 30건 한도 · 과거 미확인 구간 있음"
        else:
            cursor = following
    except DiscoveryError as exc:
        status = str(exc)
    except PermissionError:
        status = "공식 API 설정 또는 권한 필요"
    except (
        OSError,
        HTTPException,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
        OverflowError,
    ) as exc:
        status = (
            "공식 API 권한 필요"
            if isinstance(exc, HTTPError) and exc.code in (401, 403)
            else "공식 API 조회 재시도"
        )
    db.execute(
        "INSERT OR REPLACE INTO ig_scan VALUES(?,?,?,?,?,?,?,?,?,?)",
        (*key, completed, lo, hi, cursor, initial, remaining, status, bounded_at),
    )
    latest = db.execute(
        """SELECT notice FROM ig_posts WHERE target=? AND profile=? AND ready=1 AND notice IS NOT NULL
                        ORDER BY posted DESC,id DESC LIMIT 1""",
        key,
    ).fetchone()
    return json.loads(latest[0]) if latest else None


def combine(edition, rows, reason, notice):
    if not notice:
        return edition, rows, reason
    other, supplement = notice
    if edition and not rows and other != edition:
        return edition, rows, reason
    if not edition or not rows:
        return (
            (edition, rows, reason) if "불일치" in reason else (other, supplement, "")
        )
    if other != edition:
        web_days = [r.get("race") or r.get("event_start") for r in rows.values()]
        if (
            other > edition
            and all(
                d and d[:10] < next(iter(supplement.values()))["event_start"]
                for d in web_days
            )
            and past_day(web_days)
            and "불일치" not in reason
        ):
            return other, supplement, ""
        return edition, rows, reason
    # 261208TT001U_FIX02: 같은 회차·대회일의 공지가 종목을 명시할 때만 미확인 종목을 대체한다.
    if (
        len(rows) == 1
        and next(iter(rows)) in ("대회", "미확인", "미공개", "본접수")
        and "대회" not in supplement
    ):
        placeholder = next(iter(rows.values()))
        day = (placeholder.get("race") or placeholder.get("event_start") or "")[:10]
        if day and all(
            extra.get("event_start") == day for extra in supplement.values()
        ):
            rows = {
                course: dict(extra, evidence=dict(extra["evidence"]))
                for course, extra in supplement.items()
            }
            if placeholder.get("race"):
                for row in rows.values():
                    row["race"] = placeholder["race"]
                    if "race" in placeholder.get("evidence", {}):
                        row["evidence"]["race"] = placeholder["evidence"]["race"]
    for course, row in rows.items():
        extra = supplement.get(course) or supplement.get("대회")
        if not extra:
            continue
        day = (row.get("race") or row.get("event_start") or "")[:10]
        if not day and extra.get("event_start"):
            row["event_start"] = extra["event_start"]
            row.setdefault("evidence", {})["event_start"] = extra["evidence"][
                "event_start"
            ]
            row.get("field_status", {}).pop("race", None)
        elif extra.get("event_start") and day != extra["event_start"]:
            evidence = row.setdefault("evidence", {})
            row["event_start"] = day
            if "event_start" not in evidence and "race" in evidence:
                evidence["event_start"] = dict(evidence["race"])
            row.setdefault("comparisons", {}).setdefault("event_start", []).append(
                dict(
                    url=extra["evidence"]["event_start"]["url"],
                    value=extra["event_start"],
                )
            )
            row.setdefault("field_status", {})["event_start"] = "근거 불일치"
            row.setdefault("field_status", {})["race"] = "근거 불일치"
            reason = "대회일 근거 불일치"
        for field in ("start", "close", "fee"):
            if (
                field not in extra
                or extra[field] in ("미공개", "미확인", None)
                or row.get("field_status", {}).get(field)
                in ("근거 불일치", "해당 없음")
                or row.get(field) == "해당 없음"
            ):
                continue
            proof = extra["evidence"][field]
            if row.get(field) in (None, "", "미공개", "미확인", "확인 필요"):
                row[field] = extra[field]
                row.setdefault("evidence", {})[field] = proof
                row.get("field_status", {}).pop(field, None)
            elif row[field] != extra[field]:
                row.setdefault("comparisons", {}).setdefault(field, []).append(
                    dict(url=proof["url"], value=extra[field])
                )
                row.setdefault("field_status", {})[field] = "근거 불일치"
                reason = "종목별 보완 근거 불일치"
    return edition, rows, reason


# 261208TT001U_FIX02: 최초 과거 조회는 회차·일자뿐 아니라 종목별 필수값과 접수 연도까지 판정한다.
def complete(edition, rows):
    from .race_fields import gaps
    from .registration_dates import assessment
    from .tritrack import race_day

    # 261208TT001U_FIX03: 표시 회차·종목·참가비·접수방식은 최초 과거 조회의 필수조건이 아니다.
    if not rows or not race_day(rows):
        return False
    periods = [rows["공통"]] if rows.get("공통",{}).get("core_guide") else rows.values()
    for row in periods:
        if assessment(row):
            return False
        for field in ("start","close"):
            status = row.get("field_status",{}).get(field)
            if row.get("core_guide") and field not in row:
                return False
            if status=="해당 없음" or row.get(field)=="해당 없음":
                continue
            if status or field in gaps(1,{"대회":row}).get("대회",set()):
                return False
    return True


# 261208TT001U_FIX02: 달력 기간은 같은 종목·접수 차수와 양 끝 연도가 명시된 공지로만 보완한다.
def caption_windows(row, course, caption, url, at, used):
    from .registration_dates import window, CONFLICT

    full_date = r"\d{4}\s*[년.\-/]\s*\d{1,2}\s*[월.\-/]\s*\d{1,2}일?"
    race = row.get("race") or row.get("event_start")
    if not race:
        return
    if not row.get("registration_dates"):
        # 261208TT001U_FIX02: 공식 웹에 기간 자체가 없으면 종목이 명시된 본문의 날짜 정밀도를 유지한다.
        pattern = (
            rf"(?m)^\s*(?:(일반접수|본접수|\d+차접수)\s+)?{re.escape(course)}\s+"
            rf"(?:신청|접수)기간\s*[:：]?\s*({full_date})\s*[~～]\s*({full_date})(?!\d)"
        )
        for phase, start, end in re.findall(pattern, caption, re.I):
            period = window(
                (start + " ~ " + end).replace("/", "."),
                phase or "일반접수",
                "일반",
                race,
            )
            if period:
                period["source"] = url
                row.setdefault("registration_dates", []).append(period)
                row.setdefault("evidence", {})["registration_dates"] = {
                    "url": url,
                    "at": at,
                }
    for period in row.get("registration_dates", []):
        phase = re.escape(period["phase"])
        label = re.escape(course)
        pattern = (
            rf"(?<!\w)(?:{phase}\s+{label}|{label}\s+{phase})\s+(?:신청|접수)(?:기간)?\s*[:：]?\s*"
            rf"({full_date})\s*[~～]\s*({full_date})(?!\d)"
        )
        matches = set(re.findall(pattern, caption, re.I))
        scope = (course, period["phase"], period["audience"])
        if not matches or scope in used:
            continue
        used.add(scope)
        if len(matches) != 1:
            period.update(issue=CONFLICT, year_source=url)
            continue
        start, end = matches.pop()
        proof = window(
            (start + " ~ " + end).replace("/", "."),
            period["phase"],
            period["audience"],
            race,
        )
        if (
            not proof
            or proof["issue"]
            or not all(proof[k].endswith(period[k]) for k in ("start", "close"))
        ):
            period.update(issue=CONFLICT, year_source=url)
        elif period["precision"] == "month-day" and not period["issue"]:
            period.update(
                start=proof["start"],
                close=proof["close"],
                precision="date",
                year_source=url,
            )


def supplement(registry, target, name, profile, stored, at, result, *, revision=None):
    """Share one durable account cursor between web previews and scheduled collection."""
    from contextlib import closing
    import sqlite3
    from .registration_dates import assessment, YEAR_UNKNOWN, CONFLICT

    edition, rows, reason = result
    if not profile:
        return result
    with closing(sqlite3.connect(registry)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        # 261208TT001U_FIX03: 조회 중 삭제된 등록에는 보완 조회 진행 상태도 새로 기록하지 않는다.
        if not db.execute("SELECT 1 FROM targets WHERE id=? AND is_deleted='N' AND active=1",(target,)).fetchone():
            return result
        if revision is not None and not db.execute("SELECT 1 FROM enrollment WHERE target=? AND revision=?", (target,revision)).fetchone():
            return result
        stored = (
            stored
            or db.execute(
                "SELECT 1 FROM history WHERE target=? AND mode='manual' AND json_extract(result,'$.edition') IS NOT NULL LIMIT 1",
                (target,),
            ).fetchone()
        )
        notice = collect(
            db,
            target,
            name,
            profile,
            stored,
            complete(edition, rows),
            at,
            media_page,
            web_edition=edition,
        )
        # 261208TT001U_FIX03: 회차 없는 요강은 같은 대회 본문의 명시 일자가 일치할 때만 표시 회차를 보완한다.
        if not edition and rows.get("공통",{}).get("core_guide") and notice:
            day = rows["공통"].get("event_start")
            if day and all(r.get("event_start")==day for r in notice[1].values()) and not rows["공통"].get("event_series"):
                edition = notice[0]
                for row in rows.values():
                    row["display_edition"] = edition
            else:
                notice = None
        edition, rows, reason = combine(edition, rows, reason, notice)
        used = set()
        for caption, url in db.execute(
            """SELECT f.caption,f.url FROM ig_field_posts f JOIN ig_posts p
                USING(target,profile,id) WHERE target=? AND profile=? AND edition=? AND ready=1
                ORDER BY posted DESC,id DESC""",
            (target, profile, edition),
        ):
            if (
                caption_identity(
                    dict(
                        username=profile.rsplit("/", 1)[1],
                        caption=caption,
                        permalink=url,
                    ),
                    name,
                    profile,
                )
                != edition
            ):
                continue
            for course, row in rows.items():
                caption_windows(row, course, caption, url, at, used)
            extras = {}
            for (course, field), value in scoped_fields(caption, rows).items():
                if (course, field) in used or field not in ("start", "close", "fee"):
                    continue
                used.add((course, field))
                extra = extras.setdefault(course, {"evidence": {}})
                extra[field] = value
                extra["evidence"][field] = dict(
                    url=url, at=at, reason="보완 · 같은 회차의 종목별 공지"
                )
            if extras:
                edition, rows, reason = combine(
                    edition, rows, reason, (edition, extras)
                )
        if any(assessment(row) == CONFLICT for row in rows.values()):
            reason = CONFLICT
        elif reason in (
            YEAR_UNKNOWN,
            "공식 자료 확인 필요",
            "종목별 필수 정보 확인 필요",
        ) and complete(edition, rows):
            reason = ""
    return edition, rows, reason
