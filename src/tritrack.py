"""등록 대회 수동 1회 수집 및 로컬 미리보기."""
import argparse
from contextlib import closing, ExitStack
from datetime import datetime
import fcntl
from http.client import HTTPException
import json
import os
from pathlib import Path
import sqlite3
from tempfile import NamedTemporaryFile
from uuid import uuid4
from urllib.error import HTTPError

from .cherry_source import GUIDE, KST, LIST
from .tritrack_delivery import PRODUCTION_ID, create_queue, credentials, deliver, retire_legacy_queue
from .tritrack_sources import Pending, SOURCES
from .tritrack_public import public_snapshot
from .race_messages import display, windows, period_line
from .race_fields import gaps, instant
from .observability import Run, current_run, directory, execution

APP_ID = 0x54543035
PAIRS = {pair: name for name, pair in SOURCES.items()}
PAIRS[GUIDE, LIST] = "경주벚꽃마라톤"


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def setup(db, mode, imported):
    app_id = PRODUCTION_ID if mode == "production" else APP_ID
    if db.execute("PRAGMA application_id").fetchone()[0] == app_id:
        if imported is not None or db.execute("SELECT mode FROM settings").fetchone()[0] != mode:
            raise ValueError("가져오기와 수집 모드는 각각 새 DB에서 시작하세요.")
        if mode == "production":
            retire_legacy_queue(db)
        return
    if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
        raise ValueError("전용 미리보기 DB가 아닙니다.")
    if mode == "production" and imported is None:
        raise ValueError("새 실수집 전용 DB에 등록 목록을 먼저 가져오세요.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(f"PRAGMA application_id={app_id}")
        db.execute("CREATE TABLE settings(mode TEXT, running INTEGER)")
        db.execute("INSERT INTO settings VALUES(?,0)", (mode,))
        db.execute("""CREATE TABLE targets(id INTEGER PRIMARY KEY,name,active,guide,notice,
                   status,at,reason,observed,UNIQUE(guide,notice))""")
        db.execute("CREATE TABLE editions(target,edition,details,PRIMARY KEY(target,edition))")
        db.execute("CREATE TABLE faults(target,stage,kind,PRIMARY KEY(target,stage,kind))")
        db.execute("CREATE TABLE previews(message TEXT)")
        db.execute("CREATE TABLE pending_errors(message TEXT)")
        if mode == "production":
            create_queue(db)
        targets = imported if imported is not None else [
            (i, name, 1, *pair) for i, (name, pair) in enumerate(SOURCES.items(), 1)]
        db.executemany("INSERT INTO targets(id,name,active,guide,notice) VALUES(?,?,?,?,?)", targets)


def preview(db, title, channel=None, **fields):
    event = db.execute("INSERT INTO previews VALUES(?)", (encode(dict(title=title, **fields)),))

    if channel:
        db.execute("INSERT INTO deliveries(event_id,channel) VALUES(?,?)", (event.lastrowid, channel))


# 261205TT005U_FIX01: 모든 종목에서 확인된 대회일을 KST 달력 날짜 하나로 비교한다.
def race_day(rows):
    days = set()
    for row in ([rows["공통"]] if rows.get("공통",{}).get("core_guide") else rows.values()):
        if row.get("field_status", {}).get("race"):
            return None
        if not row.get("race") and row.get("event_start"):
            days.add(datetime.fromisoformat(row["event_start"]).date().isoformat())
            continue
        try:
            instant = datetime.fromisoformat(row.get("race") or "")
        except ValueError:
            return None
        if instant.tzinfo is None:
            return None
        days.add(instant.astimezone(KST).date().isoformat())
    return days.pop() if len(days) == 1 else None


# 261205TT005U_FIX01: 기존 editions 행을 최초 저장 증거로 재사용해 이전 DB에서도 중복 알림을 막는다.
def period_changed(before, after):
    if not before or not after:
        return False
    a, b = instant(before), instant(after)
    if a and b:
        return a != b
    if (a or b) and (len(before) == 10 or len(after) == 10):
        return (a.astimezone(KST).date().isoformat() if a else before) != (
            b.astimezone(KST).date().isoformat() if b else after)
    return before != after


def registration_gaps(rows):
    missing = []
    if not rows or not race_day(rows):
        missing.append("대회일자 미확인")
    if not any(start or close for start, close in windows(rows).values()):
        missing.append("접수기간 미확인")
    return missing


def registration_schema(db):
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='confirmed_registration'").fetchone():
        db.execute("CREATE TABLE confirmed_registration(target INTEGER PRIMARY KEY)")
        for target, details in db.execute("SELECT target,details FROM editions"):
            if not registration_gaps(json.loads(details)):
                db.execute("INSERT OR IGNORE INTO confirmed_registration VALUES(?)", (target,))
    db.execute("CREATE TABLE IF NOT EXISTS registration_failures(target,revision,reason,PRIMARY KEY(target,revision))")
    db.execute("CREATE TABLE IF NOT EXISTS registration_checks(target,revision,at,PRIMARY KEY(target,revision))")


def save_edition(db, target, name, edition, rows, reason, guide, at, channel=None, *, registered=False, notify=True):
    if edition is None or not rows:
        return
    previous = db.execute("SELECT details FROM editions WHERE target=? AND edition=?", (target, edition)).fetchone()
    # 261208TT001U_FIX03: 새 관측에서 불확실한 항목만 마지막 확정값으로 유지한다.
    core = rows.get("공통",{}).get("core_guide")
    if core:
        prior_rows = json.loads(previous[0]) if previous else {}
        rows = json.loads(encode(rows))
        for course,row in rows.items():
            prior = prior_rows.get(course,{})
            for key in ("event_start","start","close","display_edition"):
                value, previous_value = row.get(key), prior.get(key)
                loses_time = (key in ("start","close") and isinstance(value,str) and len(value)==10
                              and isinstance(previous_value,str) and previous_value.startswith(value+"T"))
                if (value is None or loses_time) and previous_value is not None:
                    row[key] = prior[key]
                    row.get("field_status",{}).pop(key,None)
                    if key in prior.get("evidence",{}):
                        row["evidence"][key] = prior["evidence"][key]
    old_day = race_day(json.loads(previous[0])) if previous else None
    day = race_day(rows)
    if any(row.get("field_status",{}).get("race") == "근거 불일치" for row in rows.values()):
        return
    if not day and previous and not core:
        return
    stored = {course: dict(row) for course, row in rows.items()}
    if previous:
        old = json.loads(previous[0])
        for course, current in stored.items():
            prior = old.get(course, {})
            if not prior or "evidence" not in current:
                continue
            evidence = dict(current["evidence"])
            current["evidence"] = evidence
            missing = gaps(edition, {course: current}).get(course, set())
            prior_missing = gaps(edition, {course: prior}).get(course, set())
            for field in ("fee", "start", "close"):
                if field not in prior or field in prior_missing:
                    continue
                supplement = evidence.get(field, {}).get("reason", "").startswith("보완")
                conflict = current.get("field_status", {}).get(field) == "근거 불일치"
                if field in missing or conflict or (supplement and current.get(field) != prior[field]):
                    current[field] = prior[field]
                    if field in prior.get("evidence", {}):
                        evidence[field] = prior["evidence"][field]
                    current["field_status"] = dict(current.get("field_status", {}))
                    current["field_status"][field] = "확인 필요 · 마지막 확정값 유지"
    if previous:
        for course, prior in old.items():
            stored.setdefault(course, prior)
    for current in stored.values():
        for item in current.get("reviews", []):
            field = item["field"]
            if (item["status"] != "정상 · 수동 확인"
                    and current.get("field_status", {}).get(field) != "확인 필요 · 마지막 확정값 유지"):
                current.pop(field, None)
    db.execute("""INSERT INTO editions VALUES(?,?,?) ON CONFLICT(target,edition)
                  DO UPDATE SET details=excluded.details""", (target, edition, encode(stored)))
    # 261205TT005U_FIX01: 이미 지난 회차는 당일 시각까지 확인해 알림에서 제외한다.
    db.execute("CREATE TABLE IF NOT EXISTS deferred_registration(target,edition,PRIMARY KEY(target,edition))")
    if ((not day and core) or ("불일치" in (reason or "") and not core and not registered) or any(
            i["status"] != "정상 · 수동 확인" and (not registered or i["field"] in ("race","start","close"))
                                   for row in rows.values() for i in row.get("reviews", []))):
        if not previous:
            db.execute("INSERT OR IGNORE INTO deferred_registration VALUES(?,?)",(target,edition))
        return
    if not notify or not day:
        return
    if not registered and (day < at[:10] or (day == at[:10] and all(
            row.get("race") and datetime.fromisoformat(row["race"]) <= datetime.fromisoformat(at)
            for row in rows.values()))):
        return
    if registered and (registration_gaps(stored) or (not previous and registration_gaps(rows))):
        return
    if not core and db.execute("SELECT 1 FROM editions WHERE target=? AND edition>? LIMIT 1",(target,edition)).fetchone():
        return
    fields = dict(대상=target, 대회=name, 회차=rows["공통"].get("display_edition") if core else edition, 출처=guide)
    # 261205TT005U_FIX01: 접수 확인 필요는 표시하고 최초 저장과 확정 날짜 변경만 알린다.
    periods = windows(stored)
    sources = {}
    methods = {}
    for course, row in stored.items():
        method = row.get("registration_method") or ("선착순" if row.get("close") == "선착순 마감" else None)
        methods[course] = (method if method in ("선착순","래플") and not row.get("field_status",{}).get("registration_method") else "미확인")
        for field, label in (("race","대회일자"),("event_start","대회일자"),("start","접수 시작"),("close","접수 마감"),("registration_method","접수방식")):
            url = row.get("evidence",{}).get(field,{}).get("url")
            if url:
                sources[f"{course} {label}"] = url
        for period in row.get("registration_dates",[]):
            if period.get("source"):
                sources[f"{course} {period['phase']} {period['audience']} 접수기간"] = period["source"]
    if len(set(sources.values())) == 1:
        url = next(iter(sources.values()))
        sources = {"인스타그램" if "instagram.com/" in url else "공식 원문":url}
    fields["원문"] = sources
    deferred = db.execute("DELETE FROM deferred_registration WHERE target=? AND edition=?",(target,edition)).rowcount
    first = not previous or deferred
    if registered:
        first = db.execute("INSERT OR IGNORE INTO confirmed_registration VALUES(?)", (target,)).rowcount
        if not first and not previous:
            prior = db.execute("SELECT details FROM editions WHERE target=? AND edition!=? ORDER BY edition DESC LIMIT 1",
                               (target, edition)).fetchone()
            if not prior:
                return
            old = json.loads(prior[0])
            old_day = race_day(old)
    if first:
        method = next(iter(methods.values())) if len(set(methods.values())) == 1 else "\n".join(f"- {c} : {v}" for c,v in methods.items())
        preview(db, "[테스트] 대회 최초 등록", channel, **fields, 종목=list(rows),
                접수일정=[period_line(c,v) for c,v in periods.items()], 접수방식=method,
                대회일=day, 접수확인=reason or "확인")
    else:
        before, after, labels = [], [], []
        if old_day and old_day != day:
            labels.append("- 대회일자 변경")
            before.append(display(old_day,weekday=True))
            after.append(display(day,weekday=True))
        previous_periods = windows(old)
        for course, period in periods.items():
            prior = previous_periods.get(course)
            if prior and any(period_changed(a,b) for a,b in zip(prior,period)):
                if "- 접수기간 변경" not in labels:
                    labels.append("- 접수기간 변경")
                before.append(period_line(course,prior))
                after.append(period_line(course,period))
        if labels:
            preview(db, "[테스트] 대회일 변경" if old_day != day else "[테스트] 접수기간 변경", channel, **fields,
                    변경=f"{old_day} → {day}" if old_day != day else "접수기간 변경",
                    변경내용="\n".join(labels), 변경전="\n".join(before), 변경후="\n".join(after))


def record_checks(db, target, checks):
    db.execute("CREATE TABLE IF NOT EXISTS latest_source_failures(target INTEGER,url TEXT,kind TEXT,at TEXT)")
    db.execute("DELETE FROM latest_source_failures WHERE target=?",(target,))
    db.executemany("INSERT INTO latest_source_failures VALUES(?,?,?,?)",
                   [(target,c["url"],c["status"],c["at"]) for c in checks if c["status"] != "조회"])
    db.executemany("INSERT OR REPLACE INTO source_checks VALUES(?,?,?,?)",
                   [(target, item["url"], item["at"], item.get("comparison", item["status"])) for item in checks])


# 261208TT001U_FIX02: 수동 미리보기와 예약 배치가 대상 하나의 동일한 공식 웹·보완 경로를 사용한다.
def registered_snapshot(name, pair, live, collector, registry, target, profile, stored, at, reader=None, *, legacy=(), preview_only=False, revision=None):
    from .public_http import PublicReader
    from .tritrack_public import generic_snapshot
    from .instagram import supplement

    adapter = PAIRS.get(pair)
    failure = None
    try:
        if adapter and adapter != name:
            raise Pending("등록 대회와 공식 원본 불일치")
        if not adapter:
            if not live and reader is None:
                raise Pending("격리 원본 없음")
            result = generic_snapshot(name, pair, reader or PublicReader())
        elif live and collector is public_snapshot:
            result = collector(adapter, live, read=reader or PublicReader())
        else:
            result = collector(adapter, live)
        edition, rows, reason, *checks = result
    except Pending as exc:
        edition, rows, reason, checks = None, {}, str(exc), [getattr(exc, "source_results", [])]
    except (OSError, HTTPException) as exc:
        if not profile:
            raise
        failure = exc
        edition, rows, reason, checks = None, {}, "공식 웹 조회 실패", [getattr(exc, "source_results", [])]
    # 261208TT001U_FIX03: 표시 회차와 내부 행사 키를 구분해 수동·예약 양쪽에서 같은 기록을 사용한다.
    core = rows.get("공통",{}).get("core_guide")
    if profile and not (adapter and adapter != name):
        edition, rows, reason = supplement(registry,target,name,profile,stored,at,(edition,rows,reason), revision=revision)
    if core and rows.get("공통",{}).get("core_guide"):
        from .official_event import bind
        edition = bind(registry,target,name,pair,rows["공통"],legacy() if callable(legacy) else legacy,preview_only,revision=revision)
        if not edition:
            return None,rows,"행사 연결 확인 필요",checks,failure
    if registration_gaps(rows) and checks and any(
            item.get("status","").startswith(("HTTP ", "조회 실패")) for item in checks[0]):
        failure = failure or OSError("공식 자료 조회 실패")
    if profile and registration_gaps(rows):
        with closing(sqlite3.connect(registry)) as web:
            if web.execute("SELECT 1 FROM sqlite_master WHERE name='ig_scan'").fetchone():
                scan = web.execute("SELECT status FROM ig_scan WHERE target=? AND profile=?", (target,profile)).fetchone()
                if scan and scan[0] == "미처리 구간 있음":
                    reason = "인스타그램 조회 진행 중"
                elif scan and any(word in scan[0] for word in ("권한","재시도","제한","설정","조회 불가")):
                    failure = failure or OSError("공식 인스타그램 조회 미완료")
    if failure and not rows:
        raise failure
    return edition, rows, reason, checks, failure


def batch(db, live, collector=public_snapshot, now=None, channel=None, targets=None, reader=None):
    from contextlib import nullcontext
    from .race_enrollment import Schedule
    scheduled = isinstance(targets, Schedule)
    run = current_run.get()
    run_id = run.id if run else str(uuid4())
    at = (now or datetime.now(KST)).astimezone(KST).isoformat()
    with db:
        if scheduled:
            registration_schema(db)
        db.execute("""CREATE TABLE IF NOT EXISTS source_checks(
            target INTEGER, url TEXT, at TEXT, status TEXT, PRIMARY KEY(target,url))""")
        previous_run = db.execute("SELECT running FROM settings").fetchone()[0]
        if previous_run:
            preview(db, "[테스트] 배치 오류", channel if previous_run == channel else None, 상태="이전 배치 중단", 실행ID=run_id, 발생시각=at, 단계="중단 감지", 원인="이전 실행 미완료")
        db.execute("UPDATE settings SET running=?", (channel or 1,))
    if targets is None:
        targets = db.execute("SELECT id,name,active,guide,notice FROM targets ORDER BY id").fetchall()
    for target, name, active, guide, notice in targets:
        if run:
            run.slot += 1
        adapter = PAIRS.get((guide, notice))
        if not active or (not adapter and not scheduled):
            with db:
                db.execute("UPDATE targets SET status=?,reason=? WHERE id=?",
                           ("비활성" if not active else "미지원", "수집 대상 제외", target))
            if run:
                run.target("skipped", "inactive" if not active else "unsupported")
            continue
        version = [(target, targets.revisions[target])] if scheduled else []
        def guard(result=False):
            if not scheduled:
                return nullcontext(True)
            return targets.result_guard(db,version) if result else targets.guard(version)
        def note_fault(exc):
            kind = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
            fresh = db.execute("INSERT OR IGNORE INTO faults VALUES(?,?,?)", (target,stage,kind)).rowcount
            if fresh:
                details = dict(approved_channel=channel, 대상=target, 대회=adapter or name,
                               registry_revision=version[0][1] if scheduled else None,
                               단계=stage, 유형=kind, 실행ID=run_id, 발생시각=at)
                db.execute("INSERT INTO pending_errors VALUES(?)", (encode(details),))
        web_failure = None
        stage = "수집"
        # 261208TT001U_FIX03: 스냅샷 생성 후 삭제된 대상은 조회 전에도 등록 버전을 확인한다.
        if scheduled:
            with guard() as valid:
                if not valid:
                    continue
        try:
            if scheduled:
                stored = db.execute("SELECT 1 FROM editions WHERE target=? LIMIT 1",(target,)).fetchone()
                edition,rows,reason,checks,web_failure = registered_snapshot(
                    name,(guide,notice),live,collector,targets.registry,target,targets.profiles.get(target),stored,at,reader,revision=version[0][1],legacy=lambda: [(k,race_day(json.loads(d))) for k,d in db.execute("SELECT edition,details FROM editions WHERE target=?",(target,))])
            else:
                try:
                    edition, rows, reason, *checks = collector(adapter, live)
                except Pending as exc:
                    edition,rows,reason,checks = None,{},str(exc),[getattr(exc,"source_results",[])]
            with guard(result=True) as valid, db:
                if not valid:
                    continue
                if web_failure:
                    note_fault(web_failure)
                else:
                    db.execute("DELETE FROM faults WHERE target=? AND stage=?", (target, stage))
                stage = "저장"
                before = db.execute("SELECT COALESCE(MAX(rowid),0) FROM previews").fetchone()[0]
                # 261205TT005U_FIX01: 회차 저장과 알림을 같은 트랜잭션으로 처리한다.
                record_checks(db, target, checks[0] if checks else [])
                if scheduled:
                    from .race_review import reconcile
                    reason = reconcile(db, targets.registry, target, edition, rows, reason)
                    if any(r.get("reviews") for r in rows.values()) and checks:
                        failures = [s["status"] for s in checks[0] if s["status"] != "조회"]
                        if failures:
                            reason = reason or failures[0]
                legacy_conflict = not scheduled and any(r.get("comparisons") and r.get("field_status") for r in rows.values())
                # 261207TT001U_FIX02: 달라진 공식 날짜형 관측은 기존 확정 기간과 별도로 검토한다.
                from .registration_dates import changed_confirmed_dates, CONFLICT
                date_change = scheduled and not adapter and changed_confirmed_dates(db,target,edition,rows)
                if date_change:
                    reason = reason or CONFLICT
                optional_only = (scheduled and edition and reason == "공식 자료 확인 필요"
                                 and not registration_gaps(rows)
                                 and all(fields <= {"course","fee","edition"} for fields in gaps(edition,rows).values()))
                if (adapter or rows.get("공통",{}).get("core_guide") or not reason or optional_only
                        or (scheduled and edition and race_day(rows) and "과거 회차" in reason)) and not legacy_conflict and not date_change:
                    save_edition(db, target, adapter or name, edition, rows, reason, guide, at, channel,
                                 registered=scheduled, notify=not web_failure)
                if scheduled:
                    rev = version[0][1]
                    db.execute("INSERT OR REPLACE INTO registration_checks VALUES(?,?,?)", (target,rev,at))
                    missing = registration_gaps(rows)
                    known = db.execute("SELECT 1 FROM confirmed_registration WHERE target=?", (target,)).fetchone()
                    migrated = db.execute("SELECT 1 FROM registration_web.enrollment_owner WHERE target=?", (target,)).fetchone()
                    if missing and not known and not web_failure and reason != "인스타그램 조회 진행 중" and (not migrated or rev > 1):
                        explanation = "\n".join(missing)
                        fresh = db.execute("INSERT OR IGNORE INTO registration_failures VALUES(?,?,?)",
                                           (target,rev,explanation)).rowcount
                        db.execute("UPDATE registration_web.targets SET registration_failed='Y' WHERE id=?", (target,))
                        db.execute("UPDATE registration_web.enrollment SET state='확인 필요',reason=? WHERE target=?", (explanation,target))
                        if fresh:
                            preview(db, "[테스트] 대회 등록 실패", channel, 대상=target, 대회=name, 실패사유=explanation)
                if scheduled and channel:
                    db.execute("""CREATE TABLE IF NOT EXISTS delivery_versions(
                        event_id INTEGER,target INTEGER,revision INTEGER,PRIMARY KEY(event_id,target))""")
                    db.execute("INSERT INTO delivery_versions SELECT rowid,?,? FROM previews WHERE rowid>?",
                               (target, version[0][1], before))
                db.execute("UPDATE targets SET status=?,at=?,reason=?,observed=? WHERE id=?",
                           ("실패" if web_failure else "확인 필요" if reason else "성공", at,
                            type(web_failure).__name__ if web_failure else reason or ("" if rows else "0건"), encode(rows), target))
                db.execute("DELETE FROM faults WHERE target=? AND stage=?", (target, stage))
            if run:
                run.target("review" if reason else "success", "review" if reason else ("data" if rows else "empty"))
        except Exception as exc:
            if not scheduled and not isinstance(exc, (OSError, HTTPException, ValueError, sqlite3.Error)):
                raise
            kind = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
            with guard() as valid, db:
                if not valid:
                    continue
                record_checks(db, target, getattr(exc, "source_results", []))
                note_fault(exc)
                if scheduled:
                    db.execute("INSERT OR REPLACE INTO registration_checks VALUES(?,?,?)", (target, version[0][1], at))
                db.execute("UPDATE targets SET status='실패',at=?,reason=? WHERE id=?", (at, kind, target))
            if run:
                run.target("failed", "storage" if stage == "저장" else "collection")
    with db:
        failed = [json.loads(row[0]) for row in db.execute("SELECT message FROM pending_errors")]
        if failed:
            groups = {}
            for fault in failed:
                origin = fault.pop("approved_channel", None)
                groups.setdefault(origin, []).append(fault)
            for origin, faults in groups.items():
                versions = [(f["대상"], rev) for f in faults if (rev := f.pop("registry_revision", None)) is not None]
                preview(db, "[테스트] 배치 오류", origin, 실행ID=run_id, 발생시각=at, 실패=faults)
                if versions and origin:
                    event = db.execute("SELECT MAX(rowid) FROM previews").fetchone()[0]
                    db.execute("""CREATE TABLE IF NOT EXISTS delivery_versions(
                        event_id INTEGER,target INTEGER,revision INTEGER,PRIMARY KEY(event_id,target))""")
                    db.executemany("INSERT INTO delivery_versions VALUES(?,?,?)",
                                   [(event,i,r) for i,r in versions])
            db.execute("DELETE FROM pending_errors")
        db.execute("UPDATE settings SET running=0")


def report(db):
    db.row_factory = sqlite3.Row
    targets = [dict(row) for row in db.execute("SELECT * FROM targets ORDER BY id")]
    has_checks = db.execute("SELECT 1 FROM sqlite_master WHERE name='source_checks'").fetchone()
    for row in targets:
        row["sources"] = [dict(r) for r in db.execute("SELECT url,at,status FROM source_checks WHERE target=?", (row["id"],))] if has_checks else []
        row["observed"] = json.loads(row["observed"] or "{}")
        row["verified"] = [dict(edition=e, courses=json.loads(d)) for e, d in db.execute(
            "SELECT edition,details FROM editions WHERE target=? ORDER BY edition", (row["id"],))]
    return dict(targets=targets, previews=[json.loads(r[0]) for r in db.execute("SELECT message FROM previews ORDER BY rowid")])


# 261206TT004U_FIX01: 같은 디렉터리의 비공개 임시 파일을 다시 읽어 검증한 뒤 마지막 보고서를 교체한다.
def publish_report(path, result):
    with NamedTemporaryFile(mode="w+", encoding="utf-8", dir=path.parent,
                            prefix=".latest-result-", suffix=".tmp", delete=False) as stream:
        temp = Path(stream.name)
        try:
            json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
            stream.flush()
            stream.seek(0)
            verified = json.load(stream)
            if not isinstance(verified, dict) or not all(
                isinstance(verified.get(key), list) for key in ("targets", "previews", "deliveries")
            ):
                raise ValueError("수집 보고서 형식 오류")
            os.fsync(stream.fileno())
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def main(argv=None, collector=public_snapshot, transport=None, *, only=None, requested_at=None, fixture=False):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--production-db", type=Path, help="실수집과 운영 발송 상태 전용 DB")
    parser.add_argument("--test-collection", action="store_true", help="격리된 테스트 DB와 전용 Slack 자격 증명 사용")
    parser.add_argument("--send-slack", metavar="APPROVED_CHANNEL")
    # 261206TT004U_FIX01: Jenkins 직접 원인이 타이머뿐일 때만 예약 실행으로 계측한다.
    trigger = parser.add_mutually_exclusive_group()
    trigger.add_argument("--trigger", choices=("manual", "scheduled"), default="manual")
    trigger.add_argument("--jenkins-causes", metavar="CAUSE_CLASSES",
                         help="현재 빌드의 직접 원인 클래스명(쉼표 구분)")
    # 261206TT004U_FIX01: Jenkins가 실행 유형과 독립적으로 비공개 결과 파일을 요청할 수 있게 한다.
    parser.add_argument("--report-file", type=Path, metavar="LATEST_RESULT_JSON")
    parser.add_argument("--registry-db", type=Path, help="활성 등록 스냅샷의 웹 DB")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--show", action="store_true")
    action.add_argument("--import-targets", type=Path)
    args = parser.parse_args(argv)
    if args.test_collection:
        source = args.registry_db or args.import_targets
        if (not args.production_db or not source
                or str(args.production_db.resolve()) != os.getenv("TRITRACK_TEST_BATCH_DB")
                or str(source.resolve()) != os.getenv("TRITRACK_TEST_REGISTRY_DB")):
            parser.error("테스트 전용 등록 DB와 배치 DB 경로를 지정하세요.")
    if args.registry_db and (not args.production_db or args.show or args.import_targets):
        parser.error("--registry-db는 운영 수집 전용입니다.")
    if args.jenkins_causes is not None:
        causes = set(args.jenkins_causes.split(","))
        args.trigger = "scheduled" if causes == {"hudson.triggers.TimerTrigger$TimerTriggerCause"} else "manual"
    if args.production_db and (not args.live or args.db):
        parser.error("--production-db에는 --live가 필요하며 --db와 함께 사용할 수 없습니다.")
    if args.send_slack is not None:
        if not args.production_db or args.show or args.import_targets:
            parser.error("--send-slack은 실수집 전용 수동 배치에서만 사용할 수 있습니다.")
        try:
            if args.test_collection:
                if (not args.registry_db or not args.production_db
                        or str(args.production_db.resolve()) != os.getenv("TRITRACK_TEST_BATCH_DB")
                        or str(args.registry_db.resolve()) != os.getenv("TRITRACK_TEST_REGISTRY_DB")
                        or args.send_slack != os.getenv("TRITRACK_APPROVED_TEST_CHANNEL")
                        or args.send_slack == os.getenv("TRITRACK_APPROVED_PRODUCTION_CHANNEL")
                        or not os.getenv("TRITRACK_TEST_SLACK_BOT_TOKEN")):
                    raise ValueError("격리된 등록 DB·배치 DB와 테스트 채널을 확인하세요.")
                token = os.environ["TRITRACK_TEST_SLACK_BOT_TOKEN"]
            else:
                token = credentials(args.send_slack)
        except ValueError as exc:
            parser.error(str(exc))
    mode = "live" if args.live else "fixture"
    if args.production_db:
        mode = "production"
    path = (args.production_db or args.db or Path.home() / ".tritrack-preview" / f"{mode}.sqlite").resolve()
    # 261206TT004U_FIX01: 파일 전달은 운영 수집 전용이며 DB와 로그 디렉터리를 보호한다.
    if args.report_file:
        dest = args.report_file
        if not args.production_db or args.show or args.import_targets:
            parser.error("--report-file은 운영 실수집에만 사용할 수 있습니다.")
        if (dest.name != "latest-result.json" or dest.is_symlink() or dest.resolve() == path
                or dest.resolve().is_relative_to(directory().resolve()) or not dest.parent.is_dir()):
            parser.error("로그 밖의 별도 디렉터리에 latest-result.json을 지정하세요.")
    path.parent.mkdir(parents=True, exist_ok=True)
    imported = None
    if args.import_targets:
        source = args.import_targets.resolve(strict=True)
        if path.exists():
            parser.error("가져오기는 새 DB 경로만 허용합니다.")
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            # 261208TT001U_FIX03: 등록 목록 최초 이관 시에도 삭제 대상을 되살리지 않는다.
            where = " WHERE is_deleted='N'" if "is_deleted" in {c[1] for c in original.execute("PRAGMA table_info(targets)")} else ""
            imported = original.execute("SELECT id,name,active,guide,notice FROM targets"+where+" ORDER BY id").fetchall()
    run = Run(args.trigger) if args.production_db and not args.show and imported is None else None
    if args.production_db and imported is None and not path.is_file():
        with execution(run):
            parser.error("등록 목록을 새 실수집 전용 DB로 먼저 가져오세요.")
    if args.show and not path.is_file():
        parser.error("미리보기 DB가 없습니다.")
    queued_at = requested_at or datetime.now(KST).isoformat()
    with ExitStack() as locks:
        # Scheduled duplicates retain their existing nonblocking policy. A new-ID worker
        # can delay a scheduled run, but cannot cause the rest of its snapshot to be lost.
        if only is None:
            owner = locks.enter_context(open(str(path) + ".scheduled.lock", "a"))
            try:
                fcntl.flock(owner, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                if run:
                    run.emit("duplicate")
                raise
        if only is not None:
            instant_owner = locks.enter_context(open(str(path) + ".instant.lock", "a"))
            fcntl.flock(instant_owner, fcntl.LOCK_EX)
        lock = locks.enter_context(open(str(path) + ".lock", "a"))
        try:
            fcntl.flock(lock, fcntl.LOCK_EX if only is not None else fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            instant_owner = locks.enter_context(open(str(path) + ".instant.lock", "a"))
            try:
                fcntl.flock(instant_owner, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                fcntl.flock(lock, fcntl.LOCK_EX)
            else:
                if run:
                    run.emit("duplicate")
                raise
        with execution(run), closing(sqlite3.connect(path)) as db:
            try:
                if args.test_collection and imported is None and not db.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='test_collection_identity'").fetchone():
                    raise ValueError("테스트 수집 전용으로 초기화된 DB가 필요합니다.")
                if not args.test_collection and db.execute(
                        "SELECT 1 FROM sqlite_master WHERE name='test_collection_identity'").fetchone():
                    raise ValueError("테스트 수집 DB에서는 테스트 모드만 사용하세요.")
                setup(db, mode, imported)
                if args.test_collection and imported is not None:
                    with db:
                        db.execute("CREATE TABLE test_collection_identity(registry TEXT NOT NULL)")
                        db.execute("INSERT INTO test_collection_identity VALUES(?)", (str(args.import_targets.resolve()),))
                elif args.test_collection and db.execute("SELECT registry FROM test_collection_identity").fetchone() != (str(args.registry_db.resolve()),):
                    raise ValueError("테스트 등록 DB가 일치하지 않습니다.")
            except ValueError as exc:
                parser.error(str(exc))
            if not args.show and imported is None:
                if run:
                    run.stage = "collection"
                from .race_enrollment import eligible
                targets = eligible(args.registry_db, db, only=only) if args.registry_db else None
                if only is not None:
                    if not targets or targets.revisions.get(only) != 1:
                        return
                    with db:
                        registration_schema(db)
                    if db.execute("SELECT 1 FROM registration_checks WHERE target=? AND revision=1 AND at>=?",
                                  (only, requested_at)).fetchone():
                        return
                if targets is not None and only is None and db.execute("SELECT 1 FROM sqlite_master WHERE name='instant_checks'").fetchone():
                    targets[:] = [r for r in targets if not db.execute(
                        "SELECT 1 FROM instant_checks WHERE target=? AND revision=? AND finished>=?",
                        (r[0],targets.revisions[r[0]],queued_at)).fetchone()]
                if fixture and targets is not None:
                    targets.profiles.clear()
                batch(db, args.live and not fixture, collector, channel=args.send_slack, targets=targets)
                if only is not None:
                    with db:
                        db.execute("CREATE TABLE IF NOT EXISTS instant_checks(target PRIMARY KEY,revision,finished)")
                        db.execute("INSERT OR REPLACE INTO instant_checks VALUES(?,?,?)",
                                   (only,targets.revisions[only],datetime.now(KST).isoformat()))
                if args.send_slack is not None:
                    from .tritrack_slack import slack
                    run.stage = "delivery"
                    if args.registry_db:
                        deliver(db, args.send_slack, token, transport or slack, schedule=targets, only=only)
                    else:
                        deliver(db, args.send_slack, token, transport or slack)
            # 261206TT004U_FIX01: 명시적 파일 출력은 배치 잠금 안에서 완료하고 콘솔 출력을 생략한다.
            if args.report_file and run.delivery_failed:
                raise RuntimeError("발송 미완료로 이전 보고서를 유지합니다.")
            if run and run.trigger == "scheduled" and not args.report_file:
                # Jenkins captures stdout. Only the dedicated telemetry stream is intended for logs.
                return
            if only is not None:
                return
            result = report(db)
            if args.production_db:
                result["deliveries"] = [dict(row) for row in db.execute("SELECT * FROM deliveries ORDER BY event_id")]
            if args.report_file:
                run.stage = "report"
                publish_report(args.report_file, result)
                return
            print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
