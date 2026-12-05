"""등록 대회 수동 1회 수집 및 로컬 미리보기."""
import argparse
from contextlib import closing
from datetime import datetime
import fcntl
from http.client import HTTPException
import json
from pathlib import Path
import sqlite3
from uuid import uuid4
from urllib.error import HTTPError

from .cherry_source import GUIDE, KST, LIST
from .tritrack_sources import Pending, SOURCES, snapshot

APP_ID = 0x54543035
PAIRS = {pair: name for name, pair in SOURCES.items()}
PAIRS[GUIDE, LIST] = "경주벚꽃마라톤"


def encode(value):
    return json.dumps(value, ensure_ascii=False)


def setup(db, mode, imported):
    if db.execute("PRAGMA application_id").fetchone()[0] == APP_ID:
        if imported is not None or db.execute("SELECT mode FROM settings").fetchone()[0] != mode:
            raise ValueError("가져오기와 수집 모드는 각각 새 DB에서 시작하세요.")
        return
    if db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
        raise ValueError("전용 미리보기 DB가 아닙니다.")
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute(f"PRAGMA application_id={APP_ID}")
        db.execute("CREATE TABLE settings(mode TEXT, running INTEGER)")
        db.execute("INSERT INTO settings VALUES(?,0)", (mode,))
        db.execute("""CREATE TABLE targets(id INTEGER PRIMARY KEY,name,active,guide,notice,
                   status,at,reason,observed,UNIQUE(guide,notice))""")
        db.execute("CREATE TABLE editions(target,edition,details,PRIMARY KEY(target,edition))")
        db.execute("CREATE TABLE faults(target,stage,kind,PRIMARY KEY(target,stage,kind))")
        db.execute("CREATE TABLE previews(message TEXT)")
        db.execute("CREATE TABLE pending_errors(message TEXT)")
        targets = imported if imported is not None else [
            (i, name, 1, *pair) for i, (name, pair) in enumerate(SOURCES.items(), 1)]
        db.executemany("INSERT INTO targets(id,name,active,guide,notice) VALUES(?,?,?,?,?)", targets)


def preview(db, title, **fields):
    db.execute("INSERT INTO previews VALUES(?)", (encode(dict(title=title, **fields)),))


def batch(db, live, collector=snapshot, now=None):
    run_id = str(uuid4())
    at = (now or datetime.now(KST)).astimezone(KST).isoformat()
    with db:
        if db.execute("SELECT running FROM settings").fetchone()[0]:
            preview(db, "[테스트] 배치 오류", 상태="이전 배치 중단", 실행ID=run_id, 발생시각=at, 단계="중단 감지", 원인="이전 실행 미완료")
        db.execute("UPDATE settings SET running=1")
    for target, name, active, guide, notice in db.execute("SELECT id,name,active,guide,notice FROM targets ORDER BY id").fetchall():
        adapter = PAIRS.get((guide, notice))
        if not active or not adapter:
            with db:
                db.execute("UPDATE targets SET status=?,reason=? WHERE id=?",
                           ("비활성" if not active else "미지원", "수집 대상 제외", target))
            continue
        stage = "수집"
        try:
            try:
                edition, rows, reason = collector(adapter, live)
            except Pending as exc:
                edition, rows, reason = None, {}, str(exc)
            with db:
                db.execute("DELETE FROM faults WHERE target=? AND stage=?", (target, stage))
            stage = "저장"
            with db:
                if rows and not reason:
                    fresh = db.execute("INSERT OR IGNORE INTO editions VALUES(?,?,?)",
                                       (target, edition, encode(rows))).rowcount
                    db.execute("UPDATE editions SET details=? WHERE target=? AND edition=?", (encode(rows), target, edition))
                    if fresh and all(row["race"] > at for row in rows.values()):
                        preview(db, "[테스트] 대회 최초 등록", 대상=target, 대회=adapter, 회차=edition,
                                종목=list(rows), 접수일정=[f"{c} {r['start']} ~ {r['close']}" for c, r in rows.items()],
                                대회일=next(iter(rows.values()))["race"], 출처=guide)
                db.execute("UPDATE targets SET status=?,at=?,reason=?,observed=? WHERE id=?",
                           ("확인 필요" if reason else "성공", at, reason or ("" if rows else "0건"), encode(rows), target))
                db.execute("DELETE FROM faults WHERE target=? AND stage=?", (target, stage))
        except (OSError, HTTPException, ValueError, sqlite3.Error) as exc:
            kind = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else type(exc).__name__
            with db:
                fresh = db.execute("INSERT OR IGNORE INTO faults VALUES(?,?,?)", (target, stage, kind)).rowcount
                if fresh:
                    db.execute("INSERT INTO pending_errors VALUES(?)",
                               (encode(dict(대상=target, 대회=adapter, 단계=stage, 유형=kind, 실행ID=run_id, 발생시각=at)),))
                db.execute("UPDATE targets SET status='실패',at=?,reason=? WHERE id=?", (at, kind, target))
    with db:
        failed = [json.loads(row[0]) for row in db.execute("SELECT message FROM pending_errors")]
        if failed:
            preview(db, "[테스트] 배치 오류", 실행ID=run_id, 발생시각=at, 실패=failed)
            db.execute("DELETE FROM pending_errors")
        db.execute("UPDATE settings SET running=0")


def report(db):
    db.row_factory = sqlite3.Row
    targets = [dict(row) for row in db.execute("SELECT * FROM targets ORDER BY id")]
    for row in targets:
        row["observed"] = json.loads(row["observed"] or "{}")
        row["verified"] = [dict(edition=e, courses=json.loads(d)) for e, d in db.execute(
            "SELECT edition,details FROM editions WHERE target=? ORDER BY edition", (row["id"],))]
    return dict(targets=targets, previews=[json.loads(r[0]) for r in db.execute("SELECT message FROM previews ORDER BY rowid")])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    parser.add_argument("--live", action="store_true")
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--show", action="store_true")
    action.add_argument("--import-targets", type=Path)
    args = parser.parse_args()
    mode = "live" if args.live else "fixture"
    path = (args.db or Path.home() / ".tritrack-preview" / f"{mode}.sqlite").resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    imported = None
    if args.import_targets:
        source = args.import_targets.resolve(strict=True)
        if path.exists():
            parser.error("가져오기는 새 DB 경로만 허용합니다.")
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as original:
            imported = original.execute("SELECT id,name,active,guide,notice FROM targets ORDER BY id").fetchall()
    if args.show and not path.is_file():
        parser.error("미리보기 DB가 없습니다.")
    with open(str(path) + ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with closing(sqlite3.connect(path)) as db:
            setup(db, mode, imported)
            if not args.show and imported is None:
                batch(db, args.live)
            print(json.dumps(report(db), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
