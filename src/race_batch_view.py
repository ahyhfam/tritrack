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
    if re.fullmatch(r"https://(?:www\.)?instagram\.com/(?:p|reel)/[A-Za-z0-9_-]+/?",url):
        return url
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
        label = course if course == "대회" or re.fullmatch(r"하프(?:코스)?|(?:4|5|10)(?:[kK](?:[mM])?)(?:코스|커플런| (?:고등부|중등부|초등부))?|초급\s*[12]|중급|상급|본접수", course) else "미확인"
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
        # 261208TT001U_FIX03: 날짜만 공개한 신청 안내는 정밀도와 원문을 그대로 화면에 전달한다.
        if row.get("core_guide"):
            start = start or calendar_day(row.get("start"))
            close = close or calendar_day(row.get("close"))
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
        result.append(dict(display_edition=row.get("display_edition"),core_guide=bool(row.get("core_guide")),conflict_sources={key:[p for p in proofs if safe_source(p.get("url"),plan)] for key,proofs in row.get("conflict_sources",{}).items()},registration_dates=windows,diagnostics=diagnostics,periods=periods,reviews=reviews, course=label, place=row.get("place"), address=row.get("address"), meeting=row.get("meeting"), departure=row.get("departure"), race=kst(row.get("race")), event_start=calendar_day(row.get("event_start")),
                           event_end=calendar_day(row.get("event_end")), start=start, close=close,
                           general_close=general if isinstance(general,str) and re.fullmatch(r"\d{1,2}월\s*\d{1,2}일",general) else None,
                           fee=fee if type(fee) is int and fee >= 0 else None, notes=notes, sources=sources, times=times,
                           invalid=sorted(gaps(1, {course: row}).get(course, set()) |
                                          {k for k,v in row.get("field_status", {}).items()
                                           if v and v != "확인 필요 · 마지막 확정값 유지"})))
    return result


# 261209TT001U_FIX02: 저장된 공식 사유만 안전한 화면 문구로 매핑하고 출처·처리 오류는 별도로 보존한다.
REGISTRATION_REASONS = {
    "접수 공지 확인 필요": "접수 공지 확인 필요",
    "추출 실패: 접수 공지 확인 필요": "접수 공지 확인 필요",
    "접수 연도 미확인": "접수 연도 미확인",
    "공식 접수처 과거 회차·접수일 미공개": "공식 접수처에 과거 회차만 표시 · 접수일 미공개",
    "공식 접수처 회차·접수일 미공개": "공식 접수처 회차·접수일 미공개",
}


def short_reason(status, reason, observed=()):
    if status in ("실패","시스템 오류"):
        if isinstance(reason, str) and re.fullmatch(r"HTTP [45]\d\d", reason):
            return reason
        return "수집 실패"
    if status == "확인 필요":
        if reason in REGISTRATION_REASONS:
            return REGISTRATION_REASONS[reason]
        if reason in ("인스타그램 조회 진행 중","조회 진행 중"):
            return reason
        scoped = re.fullmatch(r"(.{1,32}) (대회일자|접수 시작일|접수 마감일|참가비) (자료 누락|날짜 순서 오류|값 불일치|다시 확인 필요)", reason or "")
        if scoped and any(item["course"] == scoped[1] for item in observed):
            return f"{scoped[1]} {scoped[2]} 미확인" if scoped[3] == "자료 누락" else reason
        if reason in ("접수 연도 미확인","접수기간 근거 불일치","날짜 확인 필요","일반 신청기간 확인 필요"):
            return reason
        if "근거 불일치" in (reason or ""):
            return "근거 불일치"
        if "불일치" in (reason or "") or "연결 확인" in (reason or ""):
            return "출처 불일치"
        for phrase in ("날짜 순서 오류", "미공개", "자료 누락·추출 실패", "추출 실패", "회차 확인 필요"):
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
                    if status not in ("성공","확인 필요","실패","미수집","비활성","조회 진행 중","시스템 오류","출처 불일치","날짜 순서 오류"):
                        raise ValueError("invalid status")
                    prior = db.execute("""SELECT edition,details FROM editions WHERE target=? AND typeof(edition)='integer'
                                       ORDER BY edition DESC LIMIT 1""", (key,)).fetchone()
                    observed = courses(row[6],plan) if status in ("성공","확인 필요") else []
                    result = dict(status=status, at=kst(row[4]), reason=short_reason(status,row[5],observed),
                                  observed=observed,
                                  confirmed=courses(prior[1],plan) if prior else [], edition=prior[0] if prior else None)
                    # 261209TT001U_FIX02: 원본 판단을 아는 읽기 경로에서만 단순 누락 안내를 허용한다.
                    reason = row[5] or ""
                    result["show_missing"] = status == "성공" or (status == "확인 필요" and (
                        reason in REGISTRATION_REASONS or reason in {
                            "", "미공개", "확인 필요", "공식 자료 확인 필요", "종목별 필수 정보 확인 필요",
                            "종목별 접수 정보 확인 필요", "자료 누락"
                        } or (reason.endswith(" 자료 누락") and result["reason"].endswith(" 미확인"))))
                    result["history"] = [dict(edition=e,courses=courses(details,plan)) for e,details in
                                         db.execute("SELECT edition,details FROM editions WHERE target=? AND edition<? ORDER BY edition DESC",
                                                    (key,prior[0]))] if prior else []
                    if types.get("latest_source_failures") == "table":
                        result["failures"] = [dict(url=url,kind=kind,at=kst(at)) for url,kind,at in db.execute(
                            "SELECT url,kind,at FROM latest_source_failures WHERE target=?",(key,))
                            if safe_source(url,plan) and re.fullmatch(r"HTTP [45]\d\d|조회 실패|추출 실패",kind)]
                results[key] = result
        return results
    except (sqlite3.Error, OSError, RuntimeError, ValueError, TypeError, AttributeError, RecursionError, OverflowError):
        return {t["id"]: {"status":"조회 불가", "reason":"운영 배치 DB 읽기 실패"} for t in targets}
