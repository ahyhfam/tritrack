"""Local registry and transactional manual collection batches."""
from contextlib import closing, contextmanager
from datetime import datetime
import fcntl
import hmac
import secrets
import json
import sqlite3
from urllib.parse import urlsplit
from uuid import UUID

from .cherry import FIXTURE, fixture_reader, store
from .cherry_source import GUIDE, KST, LIST, collect, fetch
from .public_http import resolve_public, validate
from .tritrack import PAIRS


class Busy(Exception):
    pass


class SourceChange(Exception):
    def __init__(self, previous, proposed, token):
        self.details = {"previous": previous, "proposed": proposed, "token": token,
                        "domain_changed": any(urlsplit(a).hostname != urlsplit(b).hostname
                                              for a, b in zip(previous, proposed))}



def official_url(value):
    value = value.strip()
    url = validate(value)
    return url._replace(scheme=url.scheme.lower(), netloc=url.netloc.lower(), path=url.path or "/").geturl()


class Manager:
    def __init__(self, path, fixture=FIXTURE, adapters=None, aliases=None):
        self.aliases = dict(aliases or {})
        self.confirm_key = secrets.token_bytes(32)
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.adapters = adapters if adapters is not None else {
            (GUIDE, LIST): lambda live: collect(fetch if live else fixture_reader(fixture))}
        self.supported_pairs = PAIRS if adapters is None else self.adapters
        with closing(self.connect()) as db:
            # 261205TT004C_FIX01: 기존 ID를 유지하면서 요강·공지 주소 쌍으로 원본을 구분한다.
            with self.writer(), db:
                db.execute("BEGIN IMMEDIATE")
                old = db.execute("SELECT sql FROM sqlite_master WHERE name='targets'").fetchone()
                if old and "UNIQUE(guide,notice)" not in old[0]:
                    db.execute("ALTER TABLE targets RENAME TO targets_old")
                db.execute("""CREATE TABLE IF NOT EXISTS targets(
                    id INTEGER PRIMARY KEY, name TEXT NOT NULL, guide TEXT NOT NULL,
                    notice TEXT NOT NULL, active INTEGER NOT NULL, UNIQUE(guide,notice))""")
                if old and "UNIQUE(guide,notice)" not in old[0]:
                    db.execute("INSERT INTO targets SELECT id,name,guide,notice,active FROM targets_old")
                    db.execute("DROP TABLE targets_old")
                if "sport" not in {col[1] for col in db.execute("PRAGMA table_info(targets)")}:
                    db.execute("ALTER TABLE targets ADD COLUMN sport TEXT")
                from .race_enrollment import install
                install(db)
            db.executescript("""
                CREATE TABLE IF NOT EXISTS review_decisions(id INTEGER PRIMARY KEY,target INTEGER,course TEXT,field TEXT,
                    fingerprint TEXT,action TEXT,choice INTEGER,reason TEXT,at TEXT,payload TEXT);
                CREATE TABLE IF NOT EXISTS batches(token TEXT PRIMARY KEY);
                CREATE TABLE IF NOT EXISTS history(
                    id INTEGER PRIMARY KEY, target INTEGER NOT NULL, token TEXT NOT NULL,
                    at TEXT NOT NULL, mode TEXT NOT NULL, result TEXT NOT NULL, UNIQUE(target,token));
            """)

    def connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    @contextmanager
    def writer(self):
        with open(str(self.path) + ".lock", "a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Busy("다른 갱신 또는 수정이 진행 중입니다.") from exc
            yield

    # 261205TT004C_FIX01: 명시한 호스트 별칭만 통합하고 경로·쿼리·포트 차이는 보존한다.
    def source(self, guide, notice):
        def canonical(value):
            url = urlsplit(official_url(value))
            host = self.aliases.get(url.hostname, url.hostname)
            netloc = f"[{host}]" if ":" in host else host
            if url.port is not None:
                netloc += f":{url.port}"
            return url._replace(netloc=netloc).geturl()
        return canonical(guide), canonical(notice)

    def save(self, name, guide, notice, active, target=None, confirmation=None, sport=None):
        if sport is not None and sport not in ("", "마라톤", "트라이애슬론", "수영", "트레일 러닝", "기타"):
            raise ValueError("종목을 확인하세요.")
        if not isinstance(name, str) or not name.strip() or type(active) is not bool:
            raise ValueError("대회명과 활성 상태를 확인하세요.")
        proposed = self.source(guide, notice)
        if active or target is None:
            for url in dict.fromkeys(proposed):
                resolve_public(url)
        values = (name.strip(), *proposed, active)
        with self.writer(), closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if target is not None and db.execute("SELECT 1 FROM enrollment_deleted WHERE target=?", (target,)).fetchone():
                raise ValueError("삭제된 대회입니다.")
            entries = db.execute("SELECT * FROM targets WHERE id NOT IN (SELECT target FROM enrollment_deleted)").fetchall()
            if any(r["name"].casefold() == values[0].casefold() for r in entries):
                original_name = next((r["name"] for r in entries if r["id"] == target), "")
                if original_name.casefold() != values[0].casefold():
                    raise ValueError("이미 등록된 대회명입니다.")
            if target is not None:
                original = next((r for r in entries if r["id"] == target), None)
                if original is None:
                    raise ValueError("등록된 대회가 아닙니다.")
                previous = self.source(original["guide"], original["notice"])
                adapter = self.adapters.get(previous)
                same_hosts = all(urlsplit(a).hostname == urlsplit(b).hostname for a, b in zip(previous, proposed))
                same = previous == proposed or (same_hosts and adapter is not None and adapter is self.adapters.get(proposed))
                if not same:
                    if not active:
                        for url in dict.fromkeys(proposed):
                            resolve_public(url)
                    payload = json.dumps([target, previous, values]).encode()
                    token = hmac.digest(self.confirm_key, payload, "sha256").hex()
                    if not isinstance(confirmation, str) or not hmac.compare_digest(confirmation, token):
                        raise SourceChange(previous, proposed, token)
                elif confirmation is not None:
                    raise ValueError("변경안을 다시 확인하세요.")
                if db.execute("SELECT 1 FROM targets WHERE id!=? AND guide=? AND notice=?", (target,*proposed)).fetchone():
                    raise ValueError("이미 등록된 수집 원본입니다.")
                db.execute("UPDATE targets SET name=?,guide=?,notice=?,active=?,sport=COALESCE(?,sport) WHERE id=?", (*values,sport,target))
                return target
            if any((r["guide"], r["notice"]) == proposed for r in entries):
                raise ValueError("이미 등록된 수집 원본입니다.")
            deleted = db.execute("""SELECT id FROM targets JOIN enrollment_deleted ON target=id
                WHERE guide=? AND notice=?""", proposed).fetchone()
            if deleted:
                new_id = deleted[0]
                db.execute("DELETE FROM enrollment_deleted WHERE target=?", (new_id,))
                db.execute("UPDATE targets SET name=?,active=?,sport=? WHERE id=?", (values[0],active,sport,new_id))
                return new_id
            new_id = db.execute("SELECT COALESCE(MAX(target),0)+1 FROM enrollment").fetchone()[0]
            db.execute("INSERT INTO targets(id,name,guide,notice,active,sport) VALUES(?,?,?,?,?,?)", (new_id,*values,sport))
            return new_id

    def delete(self, target):
        with self.writer(), closing(self.connect()) as db, db:
            if not db.execute("UPDATE targets SET active=0 WHERE id=?", (target,)).rowcount:
                raise ValueError("등록된 대회가 아닙니다.")
            db.execute("INSERT OR IGNORE INTO enrollment_deleted VALUES(?)", (target,))
            db.execute("UPDATE enrollment SET revision=revision+1 WHERE target=?", (target,))

    def refresh(self, ids, token, live=False):
        if not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids):
            raise ValueError("갱신할 대회를 선택하세요.")
        if type(live) is not bool or not isinstance(token, str) or str(UUID(token)) != token:
            raise ValueError("갱신 요청 형식이 올바르지 않습니다.")
        mode = "live" if live else "fixture"
        with self.writer(), closing(self.connect()) as db:
            selected = []
            for i in dict.fromkeys(ids):
                row = db.execute("SELECT * FROM targets WHERE id=?", (i,)).fetchone()
                if row is None:
                    raise ValueError("등록된 대회가 아닙니다.")
                adapter = self.adapters.get(self.source(row["guide"], row["notice"]))
                if row["active"] and adapter:
                    selected.append((i, adapter))
            if not selected:
                raise ValueError("활성 상태인 지원 대회를 선택하세요.")
            with db:
                if not db.execute("INSERT OR IGNORE INTO batches VALUES(?)", (token,)).rowcount:
                    raise Busy("이미 접수된 요청입니다.")
            for i, adapter in selected:
                at = datetime.now(KST).isoformat()
                try:
                    edition, rows, issues = adapter(live)
                    with db:
                        db.execute("BEGIN IMMEDIATE")
                        result = (store(db, f"{i}:{mode}", at, edition, rows, issues)
                                  if rows else {"status": "empty", "candidates": []})
                        self.record(db, i, token, at, mode, result)
                except Exception as exc:
                    with db:
                        self.record(db, i, token, at, mode, {"status": "failed", "error": str(exc) or type(exc).__name__,
                                                            "candidates": []})
            return len(selected)

    @staticmethod
    def record(db, target, token, at, mode, result):
        db.execute("INSERT INTO history(target,token,at,mode,result) VALUES(?,?,?,?,?)",
                   (target, token, at, mode, json.dumps(result, ensure_ascii=False)))

    def view(self):
        with closing(self.connect()) as db:
            db.execute("BEGIN")
            targets = [dict(r) for r in db.execute("SELECT * FROM targets WHERE id NOT IN (SELECT target FROM enrollment_deleted) ORDER BY id")]
            has_races = db.execute("SELECT 1 FROM sqlite_master WHERE name='races'").fetchone()
            for row in targets:
                i = row["id"]
                archived = db.execute("SELECT 1 FROM enrollment_replaced WHERE target=?", (i,)).fetchone()
                try:
                    self.source(row["guide"], row["notice"])
                    safe = True
                except ValueError:
                    safe = False
                state = "배치 대상" if row["active"] and safe and not archived else "대상 제외"
                row["enrollment"] = dict(state=state, reason="새 원본으로 변경" if archived else None)
                row["supported"] = safe and self.source(row["guide"], row["notice"]) in self.supported_pairs
                row["history"] = [{**json.loads(h["result"]), "at": h["at"], "mode": h["mode"]} for h in
                                  db.execute("SELECT * FROM history WHERE target=? ORDER BY id DESC", (i,))]
                row["review_history"] = []
                for entry in db.execute("SELECT * FROM review_decisions WHERE target=? ORDER BY id DESC",(i,)):
                    item = json.loads(entry["payload"])
                    row["review_history"].append(dict(id=entry["id"],key=entry["fingerprint"],
                        edition=item["edition"],course=entry["course"],field=entry["field"],
                        action=entry["action"],reason=entry["reason"],at=entry["at"],
                        selected=item["candidates"][entry["choice"]] if entry["choice"] is not None else None))
                row["schedules"] = []
                if has_races:
                    for mode in ("fixture", "live"):
                        for r in db.execute("SELECT * FROM races WHERE source_id=? ORDER BY edition DESC,course",
                                            (f"{i}:{mode}",)):
                            row["schedules"].append(dict(mode=mode, edition=r["edition"], course=r["course"],
                                                         source=r["source_url"], **json.loads(r["details"])))
            return targets
