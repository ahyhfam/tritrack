"""등록 대회 수동 1회 수집 및 로컬 미리보기."""
import argparse
from contextlib import closing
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
from .race_fields import gaps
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
    for row in rows.values():
        try:
            instant = datetime.fromisoformat(row.get("race") or "")
        except ValueError:
            return None
        if instant.tzinfo is None:
            return None
        days.add(instant.astimezone(KST).date().isoformat())
    return days.pop() if len(days) == 1 else None


# 261205TT005U_FIX01: 기존 editions 행을 최초 저장 증거로 재사용해 이전 DB에서도 중복 알림을 막는다.
def save_edition(db, target, name, edition, rows, reason, guide, at, channel=None):
    if edition is None or not rows:
        return
    previous = db.execute("SELECT details FROM editions WHERE target=? AND edition=?", (target, edition)).fetchone()
    old_day = race_day(json.loads(previous[0])) if previous else None
    day = race_day(rows)
    if not day and previous:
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
    if any(i["status"] != "정상 · 수동 확인" for row in rows.values() for i in row.get("reviews", [])):
        return
    if not day or all(datetime.fromisoformat(row["race"]) <= datetime.fromisoformat(at) for row in rows.values()):
        return
    fields = dict(대상=target, 대회=name, 회차=edition, 출처=guide)
    # 261205TT005U_FIX01: 접수 확인 필요는 표시하고 최초 저장과 확정 날짜 변경만 알린다.
    if not previous:
        schedules = [f"{course} {row.get('start') or row.get('start_text') or '확인 필요'} ~ "
                     f"{row.get('close') or '확인 필요'}" for course, row in rows.items()]
        preview(db, "[테스트] 대회 최초 등록", channel, **fields, 종목=list(rows), 접수일정=schedules,
                대회일=day, 접수확인=reason or "확인")
    elif old_day and old_day != day:
        preview(db, "[테스트] 대회일 변경", channel, **fields, 변경=f"{old_day} → {day}")


def record_checks(db, target, checks):
    db.execute("CREATE TABLE IF NOT EXISTS latest_source_failures(target INTEGER,url TEXT,kind TEXT,at TEXT)")
    db.execute("DELETE FROM latest_source_failures WHERE target=?",(target,))
    db.executemany("INSERT INTO latest_source_failures VALUES(?,?,?,?)",
                   [(target,c["url"],c["status"],c["at"]) for c in checks if c["status"] != "조회"])
    db.executemany("INSERT OR REPLACE INTO source_checks VALUES(?,?,?,?)",
                   [(target, item["url"], item["at"], item.get("comparison", item["status"])) for item in checks])


def batch(db, live, collector=public_snapshot, now=None, channel=None, targets=None, reader=None):
    from contextlib import nullcontext
    from .race_enrollment import Schedule
    from .public_http import PublicReader
    from .tritrack_public import generic_snapshot
    scheduled = isinstance(targets, Schedule)
    run = current_run.get()
    run_id = run.id if run else str(uuid4())
    at = (now or datetime.now(KST)).astimezone(KST).isoformat()
    with db:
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
        def guard():
            return targets.guard(version) if scheduled else nullcontext(True)
        stage = "수집"
        try:
            try:
                if scheduled and adapter and adapter != name:
                    raise Pending("등록 대회와 공식 원본 불일치")
                if scheduled and not adapter:
                    if not live and reader is None:
                        raise Pending("격리 원본 없음")
                    result = generic_snapshot(name, (guide,notice), reader or PublicReader())
                elif scheduled and live and collector is public_snapshot:
                    result = collector(adapter, live, read=reader or PublicReader())
                else:
                    result = collector(adapter, live)
                edition, rows, reason, *checks = result
            except Pending as exc:
                edition, rows, reason, checks = None, {}, str(exc), [getattr(exc, "source_results", [])]
            with guard() as valid, db:
                if not valid:
                    continue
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
                if (adapter or not reason) and not legacy_conflict and not date_change:
                    save_edition(db, target, adapter or name, edition, rows, reason, guide, at, channel)
                if scheduled and channel:
                    db.execute("""CREATE TABLE IF NOT EXISTS delivery_versions(
                        event_id INTEGER,target INTEGER,revision INTEGER,PRIMARY KEY(event_id,target))""")
                    db.execute("INSERT INTO delivery_versions SELECT rowid,?,? FROM previews WHERE rowid>?",
                               (target, version[0][1], before))
                db.execute("UPDATE targets SET status=?,at=?,reason=?,observed=? WHERE id=?",
                           ("확인 필요" if reason else "성공", at, reason or ("" if rows else "0건"), encode(rows), target))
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
                fresh = db.execute("INSERT OR IGNORE INTO faults VALUES(?,?,?)", (target, stage, kind)).rowcount
                if fresh:
                    db.execute("INSERT INTO pending_errors VALUES(?)",
                               (encode(dict(approved_channel=channel, 대상=target, 대회=adapter or name, registry_revision=version[0][1] if scheduled else None, 단계=stage, 유형=kind, 실행ID=run_id, 발생시각=at)),))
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


def main(argv=None, collector=public_snapshot, transport=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--production-db", type=Path, help="실수집과 운영 발송 상태 전용 DB")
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
            imported = original.execute("SELECT id,name,active,guide,notice FROM targets ORDER BY id").fetchall()
    run = Run(args.trigger) if args.production_db and not args.show and imported is None else None
    if args.production_db and imported is None and not path.is_file():
        with execution(run):
            parser.error("등록 목록을 새 실수집 전용 DB로 먼저 가져오세요.")
    if args.show and not path.is_file():
        parser.error("미리보기 DB가 없습니다.")
    with open(str(path) + ".lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            if run:
                run.emit("duplicate")
            raise
        with execution(run), closing(sqlite3.connect(path)) as db:
            try:
                setup(db, mode, imported)
            except ValueError as exc:
                parser.error(str(exc))
            if not args.show and imported is None:
                if run:
                    run.stage = "collection"
                from .race_enrollment import eligible
                targets = eligible(args.registry_db, db) if args.registry_db else None
                batch(db, args.live, collector, channel=args.send_slack, targets=targets)
                if args.send_slack is not None:
                    from .tritrack_slack import slack
                    run.stage = "delivery"
                    if args.registry_db:
                        deliver(db, args.send_slack, token, transport or slack, schedule=targets)
                    else:
                        deliver(db, args.send_slack, token, transport or slack)
            # 261206TT004U_FIX01: 명시적 파일 출력은 배치 잠금 안에서 완료하고 콘솔 출력을 생략한다.
            if args.report_file and run.delivery_failed:
                raise RuntimeError("발송 미완료로 이전 보고서를 유지합니다.")
            if run and run.trigger == "scheduled" and not args.report_file:
                # Jenkins captures stdout. Only the dedicated telemetry stream is intended for logs.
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
