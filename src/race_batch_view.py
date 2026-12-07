"""Read a committed production collection snapshot for registered web targets."""
from contextlib import closing
from datetime import date, datetime
import json
import re
import sqlite3

from .cherry_source import GUIDE, KST, LIST, detail_number
from .public_http import validate
from .race_fields import gaps, instant
from .race_plans import PLANS, SourcePlan
from .tritrack_delivery import PRODUCTION_ID

SCHEMA = {"settings": ("mode", "running"),
          "targets": ("id", "name", "active", "guide", "notice", "status", "at", "reason", "observed"),
          "editions": ("target", "edition", "details")}
PLANS_BY_PAIR = {plan.primary: plan for plan in PLANS.values()}
PLANS_BY_PAIR[GUIDE, LIST] = PLANS["경주벚꽃마라톤"]


def kst(value):
    if isinstance(value, str):
        try:
            instant = datetime.fromisoformat(value)
            if instant.tzinfo:
                return instant.astimezone(KST).isoformat(timespec="seconds")
        except (ValueError, OverflowError):
            pass
    return None


def safe_source(url, plan):
    if not isinstance(url, str):
        return None
    try:
        validate(url)
    except ValueError:
        return None
    if url in plan.primary + plan.urls:
        return url
    if plan == PLANS["경주벚꽃마라톤"]:
        if url in (GUIDE, LIST):
            return url
        try:
            number = detail_number(url)
        except ValueError:
            return None
        if number:
            return f"{LIST}?abmode=view&code=B5&no={number}"
    elif plan.detail and plan.detail(url):
        return url
    return None


def calendar_day(value):
    try:
        return date.fromisoformat(value).isoformat()
    except (ValueError, TypeError):
        return None


def courses(raw, plan):
    values = json.loads(raw or "{}")
    if not isinstance(values, dict):
        raise ValueError("invalid courses")
    result = []
    for course, row in values.items():
        if not isinstance(row, dict):
            raise ValueError("invalid course")
        # Generic pages use explicitly labelled course names.
        label = course if re.fullmatch(r"하프(?:코스)?|(?:4|5|10)(?:[kK](?:[mM])?)(?:코스|커플런| (?:고등부|중등부|초등부))?|초급\s*[12]|중급|상급|본접수", course) else "미확인"
        if not plan.kind and re.fullmatch(r"[가-힣A-Za-z0-9 ]{1,24}(?:\([0-9.]+[kK][mM]\))?", course):
            label = course
        evidence = row.get("evidence", {})
        if not isinstance(evidence, dict):
            raise ValueError("invalid evidence")
        sources = {}
        times = {}
        for field in ("edition","course","race","event_start","event_end","fee","start","close","start_text","general_close_text","registration_periods","registration_dates"):
            proof = evidence.get(field)
            if isinstance(proof, dict):
                url = safe_source(proof.get("url"), plan)
                if url:
                    sources[field] = url
                    at = instant(proof.get("at"))
                    times[field] = at.astimezone(KST).isoformat() if at else None
        fee = row.get("fee")
        start = kst(row.get("start"))
        close = kst(row.get("close"))
        if not start and re.fullmatch(r"\d{1,2}월\s*\d{1,2}일\([월화수목금토일]\)\s*\d{1,2}시", str(row.get("start_text"))):
            start = row["start_text"] + " (연도 미확인)"
        if row.get("close") == "선착순 마감":
            close = "선착순 마감"
        general = row.get("general_close_text")
        notes = {key: status for key, status in row.get("field_status", {}).items()
                 if key in ("fee", "start", "close", "race", "course")
                 and status in ("근거 불일치", "미공개", "확인 필요 · 마지막 확정값 유지")}
        reviews = [i for i in row.get("reviews",[]) if all(safe_source(p["url"],plan) for p in i["candidates"])]
        periods = [v for v in row.get("registration_periods",[]) if isinstance(v,str) and len(v) <= 64]
        # 261207TT001U_FIX02: API는 날짜 정밀도와 승인 출처를 함께 전달하고 구 데이터는 그대로 읽는다.
        windows = [dict(p) for p in row.get("registration_dates",[]) if isinstance(p,dict)
                   and safe_source(p.get("source"),plan) and ("year_source" not in p or safe_source(p["year_source"],plan))]
        diagnostics = []
        for field in sorted(gaps(1,{course:row}).get(course,set())):
            raw = row.get(field)
            category = "날짜 순서 오류" if field in ("start","close") and instant(raw) else "자료 누락·추출 실패"
            if windows and field in ("start","close") and raw is None:
                from .registration_dates import assessment
                category = assessment(row) or category
            diagnostics.append(dict(field=field,kind=category,value=raw if instant(raw) else None,
                                    url=sources.get(field) or sources.get("course")))
        result.append(dict(registration_dates=windows,diagnostics=diagnostics,periods=periods,reviews=reviews, course=label, race=kst(row.get("race")), event_start=calendar_day(row.get("event_start")),
                           event_end=calendar_day(row.get("event_end")), start=start, close=close,
                           general_close=general if isinstance(general,str) and re.fullmatch(r"\d{1,2}월\s*\d{1,2}일",general) else None,
                           fee=fee if type(fee) is int and fee >= 0 else None, notes=notes, sources=sources, times=times,
                           invalid=sorted(gaps(1, {course: row}).get(course, set()) |
                                          {k for k,v in row.get("field_status", {}).items()
                                           if v and v != "확인 필요 · 마지막 확정값 유지"})))
    return result


def short_reason(status, reason):
    if status == "실패":
        if isinstance(reason, str) and re.fullmatch(r"HTTP [45]\d\d", reason):
            return reason
        return "수집 실패"
    if status == "확인 필요":
        if re.fullmatch(r"[가-힣A-Za-z0-9 ]{1,24} (접수 시작일|접수 마감일|참가비) (자료 누락|날짜 순서 오류|값 불일치|다시 확인 필요)", reason or ""):
            return reason
        if reason in ("접수 연도 미확인","접수기간 근거 불일치","날짜 확인 필요","일반 신청기간 확인 필요"):
            return reason
        for phrase in ("근거 불일치", "미공개", "날짜 순서 오류", "자료 누락·추출 실패", "추출 실패", "회차 확인 필요"):
            if phrase in (reason or ""):
                return phrase
        return "공식 자료 확인 필요"
    return "수집 결과 0건" if reason == "0건" else ""


def snapshot(path, targets, *, saving=False):
    if path is None:
        return {t["id"]: {"status":"조회 불가", "reason":"운영 배치 DB 미설정"} for t in targets}
    results = {}
    try:
        if not path.is_file():
            raise ValueError("unavailable")
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.15)) as db:
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            if db.execute("PRAGMA application_id").fetchone()[0] != PRODUCTION_ID:
                raise ValueError("wrong application")
            types = {r[1]:r[2] for r in db.execute("PRAGMA main.table_list") if r[0] == "main"}
            for table, columns in SCHEMA.items():
                if types.get(table) != "table":
                    raise ValueError("wrong table")
                info = db.execute(f"PRAGMA main.table_xinfo({table})").fetchall()
                expected_types = {"settings": ("TEXT", "INTEGER"),
                                  "targets": ("INTEGER",) + ("",) * 8,
                                  "editions": ("", "", "")}
                if (tuple(r[1] for r in info) != columns or any(r[6] for r in info)
                        or tuple(r[2].upper() for r in info) != expected_types[table]):
                    raise ValueError("wrong schema")
            if db.execute("SELECT mode FROM settings LIMIT 2").fetchall() != [("production",)]:
                raise ValueError("wrong mode")
            if saving and db.execute("SELECT running FROM settings").fetchone() != (0,):
                raise ValueError("batch running")
            for t in targets:
                key = t["id"]
                row = db.execute("SELECT guide,notice,active,status,at,reason,observed FROM targets WHERE id=?", (key,)).fetchone()
                if row is None:
                    result = {"status":"미수집", "reason":"배치 결과 없음"}
                elif row[:2] != (t["guide"], t["notice"]):
                    result = {"status":"등록 정보 변경"}
                elif row[3] == "미지원":
                    result = {"status":"미수집"}
                else:
                    plan = PLANS_BY_PAIR.get(row[:2]) or SourcePlan(row[:2], "", "", (), 0)
                    status = row[3] or "미수집"
                    if status not in ("성공","확인 필요","실패","미수집","비활성"):
                        raise ValueError("invalid status")
                    prior = db.execute("""SELECT edition,details FROM editions WHERE target=? AND typeof(edition)='integer'
                                       ORDER BY edition DESC LIMIT 1""", (key,)).fetchone()
                    result = dict(status=status, at=kst(row[4]), reason=short_reason(status,row[5]),
                                  observed=courses(row[6],plan) if status in ("성공","확인 필요") else [],
                                  confirmed=courses(prior[1],plan) if prior else [], edition=prior[0] if prior else None)
                    if types.get("latest_source_failures") == "table":
                        result["failures"] = [dict(url=url,kind=kind,at=kst(at)) for url,kind,at in db.execute(
                            "SELECT url,kind,at FROM latest_source_failures WHERE target=?",(key,))
                            if safe_source(url,plan) and re.fullmatch(r"HTTP [45]\d\d|조회 실패|추출 실패",kind)]
                results[key] = result
        return results
    except (sqlite3.Error, OSError, RuntimeError, ValueError, TypeError, AttributeError, RecursionError, OverflowError):
        return {t["id"]: {"status":"조회 불가", "reason":"운영 배치 DB 읽기 실패"} for t in targets}
