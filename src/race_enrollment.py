"""Versioned web registration and scheduled collection snapshots."""
import argparse
from contextlib import closing, contextmanager
from datetime import datetime
from hashlib import sha256
from pathlib import Path
import sqlite3

from .cherry_source import KST
from .tritrack import PAIRS
from .tritrack_delivery import PRODUCTION_ID

PENDING, RUNNING, RETRY, REVIEW, READY = "검증 대기", "검증 중", "재시도 대기", "확인 필요", "배치 대상"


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
    db.execute("CREATE TABLE IF NOT EXISTS enrollment_deleted(target INTEGER PRIMARY KEY)")
    db.execute("CREATE TABLE IF NOT EXISTS enrollment_migration(version INTEGER PRIMARY KEY)")
    db.execute("INSERT OR IGNORE INTO enrollment(target) SELECT id FROM targets")
    db.execute("""CREATE TRIGGER IF NOT EXISTS enrollment_insert AFTER INSERT ON targets BEGIN
        INSERT INTO enrollment(target) VALUES(new.id); END""")
    columns = {c[1] for c in db.execute("PRAGMA table_info(targets)")}
    if "registration_failed" not in columns:
        db.execute("ALTER TABLE targets ADD COLUMN registration_failed TEXT NOT NULL DEFAULT 'N' CHECK(registration_failed IN ('N','Y'))")
    db.execute("DROP TRIGGER IF EXISTS instagram_revision")
    db.execute("DROP TRIGGER IF EXISTS enrollment_update")
    db.execute("""CREATE TRIGGER IF NOT EXISTS enrollment_update AFTER UPDATE ON targets
        WHEN new.active != old.active OR new.guide != old.guide OR new.notice != old.notice OR new.name != old.name
          OR new.instagram IS NOT old.instagram
        BEGIN UPDATE enrollment SET revision=revision+1, rule=NULL,state='검증 대기',
        reason=NULL, checked=NULL,due=NULL,retries=0 WHERE target=new.id; UPDATE targets SET registration_failed='N' WHERE id=new.id; END""")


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
    pairs = [(g,n) for _,_,active,g,n in rows if active and (g is not None or n is not None)]
    if len(set(pairs)) != len(pairs):
        raise ValueError("중복된 배치 원본")
    if any(type(i) is not int or active not in (0, 1) for i, _, active, _, _ in rows):
        raise ValueError("배치 등록 목록 확인 필요")
    return rows


def registry_rows(db):
    rows = db.execute("""SELECT id,name,active,guide,notice,revision,rule,state,retries,due
                         FROM targets LEFT JOIN enrollment ON target=id WHERE is_deleted='N' ORDER BY id""").fetchall()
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


class Schedule(list):
    def __init__(self, registry):
        super().__init__()
        self.registry = registry
        self.revisions = {}
        self.profiles = {}

    @contextmanager
    def guard(self, versions):
        with closing(connect(self.registry, "rw")) as web, web:
            web.execute("BEGIN IMMEDIATE")
            yield {target for target, revision in versions if web.execute("""SELECT 1 FROM targets JOIN enrollment ON target=id
                WHERE id=? AND revision=? AND active=1 AND is_deleted='N' AND NOT EXISTS
                (SELECT 1 FROM enrollment_replaced WHERE target=id)""", (target,revision)).fetchone()}

    @contextmanager
    def result_guard(self, db, versions):
        # Commit the web failure flag, observation, and outbox event together.
        db.execute("ATTACH DATABASE ? AS registration_web", (str(self.registry),))
        try:
            with db:
                db.execute("BEGIN IMMEDIATE")
                valid = {target for target, rev in versions if db.execute("""
                    SELECT 1 FROM registration_web.targets t JOIN registration_web.enrollment e ON e.target=t.id
                    WHERE t.id=? AND e.revision=? AND t.active=1 AND t.is_deleted='N'
                    AND t.registration_failed='N' AND NOT EXISTS (
                        SELECT 1 FROM registration_web.enrollment_replaced WHERE target=t.id)
                    """, (target,rev)).fetchone()}
                yield valid
        finally:
            db.execute("DETACH DATABASE registration_web")


def eligible(registry, db, only=None):
    existing = production_rows(db)
    selected = Schedule(registry)
    with closing(connect(registry, "rw")) as migration, migration:
        if "registration_failed" not in {r[1] for r in migration.execute("PRAGMA table_info(targets)")}:
            migration.execute("BEGIN IMMEDIATE")
            install(migration)
    with closing(connect(registry, "ro")) as web, db:
        web.execute("BEGIN")
        if "instagram" in {r[1] for r in web.execute("PRAGMA table_info(targets)")}:
            selected.profiles.update(web.execute("SELECT id,instagram FROM targets WHERE instagram IS NOT NULL"))
        failed = {r[0] for r in web.execute("SELECT id FROM targets WHERE registration_failed='Y'")}
        rows = web.execute("""SELECT id,name,active,guide,notice,revision
            FROM targets JOIN enrollment ON target=id WHERE active=1 AND is_deleted='N' AND id NOT IN
            (SELECT target FROM enrollment_replaced) ORDER BY id""").fetchall()
        for i,name,active,g,n,rev in rows:
            try:
                pair = identity(g,n)
            except ValueError:
                continue
            selected.append((i,name,1,*pair))
            selected.revisions[i] = rev
        if only is not None:
            selected[:] = [r for r in selected if r[0] == only and only not in failed]
            if not selected:
                return selected
        # 261208TT001U_FIX03: 삭제된 옛 배치 행의 원본·관측을 보존하고 새 활성 ID에 같은 URL을 허용한다.
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        if any(r[3]=="u" for r in db.execute("PRAGMA index_list(targets)")):
            db.execute("ALTER TABLE targets RENAME TO previous_targets")
            db.execute("CREATE TABLE targets(id INTEGER PRIMARY KEY,name,active,guide,notice,status,at,reason,observed)")
            db.execute("INSERT INTO targets SELECT id,name,active,guide,notice,status,at,reason,observed FROM previous_targets")
            db.execute("DROP TABLE previous_targets")
            db.execute("CREATE UNIQUE INDEX active_batch_source ON targets(guide,notice) WHERE active=1")
        db.executemany("UPDATE targets SET active=0 WHERE id=?", [
            (i,) for i,_,active,_,_ in existing if active and i not in selected.revisions and only is None])
        if only is not None:
            for _, _, _, guide, notice in selected:
                db.execute("UPDATE targets SET active=0 WHERE id!=? AND guide=? AND notice=? AND active=1",
                           (only,guide,notice))
        # Release outdated URL pairs together so a transfer between IDs cannot hit UNIQUE.
        for i, name, active, g, n in selected:
            db.execute("""UPDATE targets SET guide=NULL,notice=NULL,at=NULL,status=NULL,reason=NULL,observed=NULL
                WHERE (id=? AND (guide IS NOT ? OR notice IS NOT ?))
                   OR (active=1 AND id!=? AND guide=? AND notice=?)""", (i,g,n,i,g,n))
        db.executemany("""INSERT INTO targets(id,name,active,guide,notice) VALUES(?,?,?,?,?)
            ON CONFLICT(id) DO UPDATE SET name=excluded.name,active=1,
            guide=excluded.guide,notice=excluded.notice""",selected)
    selected[:] = [row for row in selected if row[0] not in failed and (only is None or row[0] == only)]
    return selected


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--registry-db", required=True, type=Path)
    p.add_argument("--migrate-from", type=Path)
    args = p.parse_args()
    if args.migrate_from:
        migrate(args.registry_db,args.migrate_from)
    else:
        print("예약 실행에서 활성 등록 목록을 사용합니다.")


if __name__ == "__main__":
    main()
