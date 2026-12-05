"""Local registry and transactional manual collection batches."""
from contextlib import closing, contextmanager
from datetime import datetime
import fcntl
import json
import sqlite3
from urllib.parse import urlsplit
from uuid import UUID

from .cherry import FIXTURE, fixture_reader, store
from .cherry_source import GUIDE, KST, LIST, collect, fetch


class Busy(Exception):
    pass


def official_url(value):
    value = value.strip()
    url = urlsplit(value)
    if (url.scheme not in ("https", "http") or not url.hostname or url.username or url.password
            or url.fragment or any(c.isspace() for c in value)):
        raise ValueError("공식 HTTP(S) 주소를 입력하세요.")
    return url._replace(scheme=url.scheme.lower(), netloc=url.netloc.lower(), path=url.path or "/").geturl()


class Manager:
    def __init__(self, path, fixture=FIXTURE, adapters=None):
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.adapters = adapters if adapters is not None else {
            (GUIDE, LIST): lambda live: collect(fetch if live else fixture_reader(fixture))}
        with closing(self.connect()) as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS targets(
                    id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL COLLATE NOCASE,
                    guide TEXT UNIQUE NOT NULL, notice TEXT NOT NULL, active INTEGER NOT NULL);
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

    def save(self, name, guide, notice, active, target=None):
        if not isinstance(name, str) or not name.strip() or type(active) is not bool:
            raise ValueError("대회명과 활성 상태를 확인하세요.")
        values = (name.strip(), official_url(guide), official_url(notice), active)
        with self.writer(), closing(self.connect()) as db, db:
            try:
                if target is None:
                    return db.execute("INSERT INTO targets(name,guide,notice,active) VALUES(?,?,?,?)", values).lastrowid
                if not db.execute("UPDATE targets SET name=?,guide=?,notice=?,active=? WHERE id=?",
                                  (*values, target)).rowcount:
                    raise ValueError("등록된 대회가 아닙니다.")
            except sqlite3.IntegrityError as exc:
                raise ValueError("이미 등록된 대회명 또는 요강 주소입니다.") from exc
            return target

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
                adapter = self.adapters.get((row["guide"], row["notice"]))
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
            targets = [dict(r) for r in db.execute("SELECT * FROM targets ORDER BY id")]
            has_races = db.execute("SELECT 1 FROM sqlite_master WHERE name='races'").fetchone()
            for row in targets:
                i = row["id"]
                row["supported"] = (row["guide"], row["notice"]) in self.adapters
                row["history"] = [dict(at=h["at"], mode=h["mode"], **json.loads(h["result"])) for h in
                                  db.execute("SELECT * FROM history WHERE target=? ORDER BY id DESC", (i,))]
                row["schedules"] = []
                if has_races:
                    for mode in ("fixture", "live"):
                        for r in db.execute("SELECT * FROM races WHERE source_id=? ORDER BY edition DESC,course",
                                            (f"{i}:{mode}",)):
                            row["schedules"].append(dict(mode=mode, edition=r["edition"], course=r["course"],
                                                         source=r["source_url"], **json.loads(r["details"])))
            return targets
