"""Versioned registration state. This module never writes to a collection database."""
import argparse
from contextlib import closing
from datetime import datetime, timedelta
import fcntl
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
import sqlite3
from urllib.error import HTTPError

from .cherry_source import KST
from .race_batch_view import safe_source
from .race_fields import instant
from .race_plans import PLANS
from .tritrack import PAIRS
from .tritrack_delivery import PRODUCTION_ID
from .tritrack_public import public_snapshot
from .tritrack_sources import Pending

PENDING, RUNNING, RETRY, REVIEW, READY = "검증 대기", "검증 중", "재시도 대기", "확인 필요", "배치 대상"
DELAYS = (5, 15, 60)


def rule_version():
    digest = sha256()
    for name in ("race_enrollment", "race_plans", "race_fields", "tritrack_public", "tritrack_sources",
                 "cherry_source", "tritrack", "race_batch_view", "race_manager"):
        digest.update(Path(__file__).with_name(name + ".py").read_bytes())
    return digest.hexdigest()


RULE = rule_version()


def install(db):
    db.execute("""CREATE TABLE IF NOT EXISTS enrollment(
        target INTEGER PRIMARY KEY, revision INTEGER NOT NULL DEFAULT 1, rule TEXT,
        state TEXT NOT NULL DEFAULT '검증 대기', reason TEXT, checked TEXT, due TEXT, retries INTEGER DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS enrollment_owner(
        target INTEGER PRIMARY KEY, guide TEXT, notice TEXT, UNIQUE(guide,notice))""")
    db.execute("""CREATE TABLE IF NOT EXISTS enrollment_replaced(target INTEGER PRIMARY KEY)""")
    db.execute("CREATE TABLE IF NOT EXISTS enrollment_migration(version INTEGER PRIMARY KEY)")
    db.execute("INSERT OR IGNORE INTO enrollment(target) SELECT id FROM targets")
    db.execute("""CREATE TRIGGER IF NOT EXISTS enrollment_insert AFTER INSERT ON targets BEGIN
        INSERT INTO enrollment(target) VALUES(new.id); END""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS enrollment_update AFTER UPDATE ON targets
        WHEN new.active != old.active OR new.guide != old.guide OR new.notice != old.notice OR new.name != old.name
        BEGIN UPDATE enrollment SET revision=revision+1, rule=NULL,state='검증 대기',
        reason=NULL, checked=NULL,due=NULL,retries=0 WHERE target=new.id; END""")


def connect(path, mode):
    return sqlite3.connect(path.resolve().as_uri() + "?mode=" + mode, uri=True)


def identity(guide, notice):
    from .race_manager import official_url
    return official_url(guide), official_url(notice)


def production_rows(db):
    if (db.execute("PRAGMA application_id").fetchone()[0] != PRODUCTION_ID
            or db.execute("SELECT mode FROM settings").fetchall() != [("production",)]
            or db.execute("PRAGMA quick_check").fetchall() != [("ok",)]):
        raise ValueError("운영 배치 DB 확인 필요")
    for table, columns in {"editions":"target,edition,details", "deliveries":"event_id,outcome,channel,attempted_at",
                           "targets":"id,name,active,guide,notice,status,at,reason,observed",
                           "settings":"mode,running", "previews":"message", "faults":"target,stage,kind", "pending_errors":"message"}.items():
        db.execute(f"SELECT {columns} FROM {table} LIMIT 0")
    rows = db.execute("SELECT id,name,active,guide,notice FROM targets ORDER BY id").fetchall()
    pairs = [identity(g,n) for _,_,_,g,n in rows]
    if len(set(pairs)) != len(rows):
        raise ValueError("중복된 배치 원본")
    if any(type(i) is not int or active not in (0, 1) for i, _, active, _, _ in rows):
        raise ValueError("배치 등록 목록 확인 필요")
    return rows


def registry_rows(db):
    rows = db.execute("""SELECT id,name,active,guide,notice,revision,rule,state,retries,due
                         FROM targets LEFT JOIN enrollment ON target=id ORDER BY id""").fetchall()
    if any(rev is None or active not in (0, 1) or state not in (PENDING,RUNNING,RETRY,REVIEW,READY)
           for _,_,active,_,_,rev,_,state,_,_ in rows):
        raise ValueError("검증 목록 확인 필요")
    return rows


def migrate(registry, production):
    with closing(connect(production, "ro")) as batch, closing(connect(registry, "rw")) as db, db:
        batch.execute("BEGIN")
        existing = production_rows(batch)
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA application_id").fetchone()[0] != 0:
            raise ValueError("웹 등록 DB 확인 필요")
        db.execute("SELECT target,token,result FROM history LIMIT 0")
        install(db)
        if not db.execute("INSERT OR IGNORE INTO enrollment_migration VALUES(1)").rowcount:
            return
        db.executemany("INSERT INTO enrollment_owner VALUES(?,?,?)",
                       [(i,*identity(g,n)) for i,_,_,g,n in existing])
        approved = {(i, identity(g,n), name) for i,name,active,g,n in existing if active}
        for i,name,active,g,n,rev,*_ in registry_rows(db):
            pair = identity(g,n)
            if active and rev == 1 and not replaced(db,i) and PAIRS.get(pair) == name and (i,pair,name) in approved:
                db.execute("UPDATE enrollment SET state=?,rule=?,reason=?,checked=? WHERE target=?",
                           (READY,RULE,"기존 승인 원본 이관",datetime.now(KST).isoformat(),i))


def replaced(db, target):
    return db.execute("SELECT 1 FROM enrollment_replaced WHERE target=?", (target,)).fetchone()


def check_owner(db, target, pair):
    return not db.execute("""SELECT 1 FROM enrollment_owner WHERE
        (target=? AND (guide!=? OR notice!=?)) OR (target!=? AND guide=? AND notice=?)""",
                          (target,*pair,target,*pair)).fetchone()


def observe(name, pair, collector):
    adapter = PAIRS.get(pair)
    if not adapter or adapter not in PLANS:
        return REVIEW, "승인된 수집 규칙 없음"
    if name != adapter:
        return REVIEW, "등록 대회와 공식 원본 불일치"
    try:
        edition, rows, reason, checks = collector(adapter, True)
        if any(c["status"] == "조회 실패" or c["status"].startswith("HTTP 5") or
               c["status"] == "HTTP 429" for c in checks):
            return RETRY, "공식 출처 일시 장애"
        plan = PLANS[adapter]
        if (type(edition) is not int or edition <= 0 or not rows or reason
                or any(c["status"] != "조회" or not safe_source(c["url"],plan) for c in checks)):
            return REVIEW, "공식 회차·원본 근거 확인 필요"
        seen = {c["url"] for c in checks}
        for course,row in rows.items():
            if not course or not (instant(row.get("race")) or row.get("event_start")):
                return REVIEW, "대회일·종목 확인 필요"
            evidence = row.get("evidence", {})
            for field in ("edition", "course", "race" if row.get("race") else "event_start"):
                url = evidence.get(field, {}).get("url")
                if not safe_source(url, plan) or url not in seen or row.get("field_status"):
                    return REVIEW, "종목·회차 근거 확인 필요"
        return READY, "공식 원본과 회차 확인"
    except HTTPError as exc:
        if exc.code != 429 and exc.code < 500:
            return REVIEW, "공식 출처 접근 확인 필요"
    except (OSError, HTTPException):
        pass
    except (Pending, ValueError, TypeError, KeyError, AttributeError):
        return REVIEW, "공식 자료 확인 필요"
    return RETRY, "공식 출처 일시 장애"


def verify(registry, collector=public_snapshot, clock=lambda: datetime.now(KST)):
    with open(str(registry.resolve()) + ".verify.lock", "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        with closing(connect(registry, "rw")) as db:
            if not db.execute("SELECT 1 FROM enrollment_migration WHERE version=1").fetchone():
                raise ValueError("검증 상태 이관 필요")
            with db:
                db.execute("""UPDATE enrollment SET state=?,reason=NULL,due=NULL,retries=0,rule=?
                              WHERE rule IS NOT ?""",(PENDING,RULE,RULE))
            count = 0
            candidates = db.execute("""SELECT id,name,guide,notice,revision,retries
                FROM targets JOIN enrollment ON target=id
                WHERE active=1 AND state IN (?,?,?) AND (due IS NULL OR julianday(due)<=julianday(?))
                  AND NOT EXISTS (SELECT 1 FROM enrollment_replaced WHERE target=id)
                ORDER BY id""",(PENDING,RUNNING,RETRY,clock().isoformat())).fetchall()
            for i,name,g,n,rev,retries in candidates:
                with db:
                    if not db.execute("""UPDATE enrollment SET state=?,reason='공식 원본 확인 중',due=NULL WHERE target=?
                                         AND revision=? AND rule=?""",(RUNNING,i,rev,RULE)).rowcount:
                        continue
                try:
                    pair = identity(g,n)
                    if check_owner(db,i,pair):
                        result, reason = observe(name, pair, collector)
                    else:
                        result, reason = REVIEW, "기존 배치 ID·원본 충돌"
                except ValueError:
                    result, reason = REVIEW, "등록 원본 확인 필요"
                at = clock()
                due = None
                if result == RETRY:
                    if retries < len(DELAYS):
                        due = (at + timedelta(minutes=DELAYS[retries])).isoformat()
                        retries += 1
                    else:
                        result, reason = REVIEW, "자동 재시도 소진"
                with db:
                    saved = db.execute("""UPDATE enrollment SET state=?,reason=?,checked=?,due=?,retries=?
                                  WHERE target=? AND revision=? AND rule=?""",
                               (result,reason,at.isoformat(),due,retries,i,rev,RULE)).rowcount
                    if saved and result == READY:
                        db.execute("INSERT OR IGNORE INTO enrollment_owner VALUES(?,?,?)",(i,*pair))
                count += 1
            return count


def eligible(registry, db):
    existing = production_rows(db)
    by_id = {i:identity(g,n) for i,_,_,g,n in existing}
    owners = {pair:i for i,pair in by_id.items()}
    selected = []
    with closing(connect(registry, "ro")) as web, db:
        web.execute("BEGIN")
        if not web.execute("SELECT 1 FROM enrollment_migration WHERE version=1").fetchone():
            raise ValueError("검증 상태 이관 필요")
        for i,name,active,g,n,rev,rule,state,*_ in registry_rows(web):
            if not active or replaced(web,i) or rule != RULE or state != READY:
                continue
            pair = identity(g,n)
            if PAIRS.get(pair) != name or by_id.get(i,pair) != pair or owners.get(pair,i) != i:
                continue
            if i not in by_id:
                db.execute("INSERT INTO targets(id,name,active,guide,notice) VALUES(?,?,?,?,?)",(i,name,1,*pair))
            else:
                db.execute("UPDATE targets SET active=1 WHERE id=? AND active=0",(i,))
            selected.append((i,name,1,*pair))
    return selected


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--registry-db", required=True, type=Path)
    p.add_argument("--migrate-from", type=Path)
    args = p.parse_args()
    if args.migrate_from:
        migrate(args.registry_db,args.migrate_from)
    else:
        print(verify(args.registry_db))


if __name__ == "__main__":
    main()
