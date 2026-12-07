"""Read-only collection previews and transactional web confirmations."""
from contextlib import closing, contextmanager
import fcntl
from datetime import datetime
import json
from threading import Lock
from time import monotonic
from uuid import UUID

from .cherry_source import KST
from .race_batch_view import courses, snapshot
from .race_fields import gaps, instant
from .race_plans import PLANS
from .tritrack import PAIRS
from .tritrack_public import public_snapshot
from .tritrack_sources import Pending

FIELDS = ("race", "event_start", "event_end", "start", "close", "fee")


def resolved(batch, history):
    """Use only the fields confirmed in each manual transaction (newest first)."""
    edition = max([batch.get("edition") or 0] + [h.get("edition") or 0 for h in history])
    fields = {}
    for h in history:
        if h.get("edition") != edition:
            continue
        for c in h.get("changes", []):
            key = (c["course"], c["field"])
            if c.get("after") not in (None, "", "미공개"):
                fields.setdefault(key, dict(value=c["after"], at=h.get("confirmed_at", c.get("at")),
                                            origin="수동 확인", source=c["source"]))
    if batch.get("edition") == edition:
        for row in batch.get("confirmed", []):
            if row["course"] == "미확인" or "course" in row["invalid"]:
                continue
            for field in FIELDS:
                value = row[field]
                if value is None or field in row["invalid"]:
                    continue
                key = (row["course"], field)
                manual = any(i["field"] == field and i["status"] == "정상 · 수동 확인" for i in row.get("reviews",[]))
                record = dict(value=value, origin="수동 확인" if manual else "운영 배치", source=row["sources"].get(field),
                              at=row["times"].get(field))
                old = fields.get(key)
                if old:
                    a, b = instant(old["at"]), instant(record["at"])
                    if not a or not b or (a == b and value != old["value"]):
                        fields[key] = dict(conflict=True, alternatives=[old,record])
                        continue
                    if a >= b:
                        continue
                fields[key] = record
    rows = {}
    for (course, field), record in fields.items():
        rows.setdefault(course, {})[field] = record
    return dict(edition=edition, rows=rows)


@contextmanager
def batch_reader(path):
    if path is None:
        raise ValueError("배치 기준을 확인할 수 없습니다. 다시 조회하세요.")
    try:
        lock = open(str(path) + ".lock", "rb")
        try:
            fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        except OSError:
            lock.close()
            raise
    except OSError as exc:
        raise ValueError("배치 갱신 중이거나 잠금을 확인할 수 없습니다. 다시 조회하세요.") from exc
    with lock:
        yield


class Manual:
    def __init__(self, manager, batch_db, collector=public_snapshot):
        self.manager = manager
        self.batch_db = batch_db
        self.collector = collector
        self.lock = Lock()
        self.pending = {}

    def target(self, db, target):
        row = db.execute("SELECT * FROM targets WHERE id=?", (target,)).fetchone()
        if not row or not row["active"]:
            raise ValueError("활성 대회를 다시 선택하세요.")
        pair = self.manager.source(row["guide"], row["notice"])
        if pair not in PAIRS:
            raise ValueError("승인된 수집기가 없는 대회입니다.")
        return row, pair

    def revision(self, db, target, pair, batch):
        if self.batch_db and batch["status"] in ("조회 불가", "등록 정보 변경"):
            raise ValueError("운영 기준값 확인 후 재조회하세요.")
        latest = db.execute("SELECT MAX(id) FROM history WHERE target=? AND mode='manual'", (target,)).fetchone()[0]
        return pair, latest, batch.get("edition"), batch.get("confirmed", [])

    def baseline(self, db, target):
        row, pair = self.target(db, target)
        batch = snapshot(self.batch_db, [row])[target]
        revision = self.revision(db, target, pair, batch)
        records = db.execute("SELECT id,result FROM history WHERE target=? AND mode='manual' ORDER BY id DESC",
                             (target,)).fetchall()
        history = [json.loads(h["result"]) for h in records]
        return dict(pair=pair, resolved=resolved(batch, history),
                    manual=history[0] if history else {}, revision=revision)

    def observe(self, target, base):
        name = PAIRS[base["pair"]]
        result = dict(id=target, name=name, at=datetime.now(KST).isoformat(), changes=[], issues=[],
                      source=base["pair"][0], status="변경 없음")
        try:
            edition, rows, reason, *_ = self.collector(name, True)
            result["edition"] = edition
            result["observed"] = courses(json.dumps(rows), PLANS[name])
            previous = base["manual"]
            if reason:
                result["issues"].append(reason)
            if not edition or not rows or ("불일치" in reason and reason != "종목별 보완 근거 불일치"):
                result["status"] = reason or "미공개"
                return result
            if edition < base["resolved"]["edition"]:
                result["status"] = "회차 불일치"
                return result
            confirmed = base["resolved"]["rows"] if base["resolved"]["edition"] == edition else {}
            values = {course:dict(fields) for course, fields in previous.get("values", {}).items()
                      if previous.get("edition") == edition}
            conflicts = [f"{course} · {field} · 기준값 충돌"
                         for course, records in confirmed.items()
                         for field, record in records.items() if record.get("conflict")]
            if conflicts:
                result["issues"].extend(conflicts)
                result["status"] = "기준값 충돌 · 다시 조회하세요."
                return result
            missing = gaps(edition, rows)
            for (course, raw), observed in zip(rows.items(), result["observed"]):
                invalid = missing.get(course, set())
                if "course" in invalid or observed["course"] == "미확인":
                    result["issues"].append(course+" · 코스 확인 필요")
                    continue
                for field in FIELDS:
                    value = observed[field]
                    record = confirmed.get(course, {}).get(field, {})
                    before = record.get("value")
                    source = observed["sources"].get(field)
                    note = raw.get("field_status", {}).get(field)
                    proof = raw.get("evidence", {}).get(field, {})
                    if note or field in invalid:
                        result["issues"].append(f"{course} · {field} · {note or '미공개'}")
                    elif value is not None and source and value != before:
                        if before is not None and proof.get("reason", "").startswith("보완"):
                            result["issues"].append(f"{course} · {field} · 확인 필요")
                            continue
                        result["changes"].append(dict(course=course, field=field, before=before, after=value,
                                                      source=source, at=proof.get("at") or result["at"]))
                        values.setdefault(course, {})[field] = value
            result["values"] = values
            result["status"] = "변경" if result["changes"] else (reason or ("확인 필요" if result["issues"] else "변경 없음"))
        except Pending as exc:
            result["status"] = str(exc) or "미공개"
        except Exception:
            result.update(status="실패", changes=[])
        return result

    def preview(self, ids, token):
        if not isinstance(ids, list) or not ids or any(type(i) is not int for i in ids):
            raise ValueError("갱신할 대회를 선택하세요.")
        if str(UUID(token)) != token:
            raise ValueError("요청 번호를 확인하세요.")
        ids = list(dict.fromkeys(ids))
        with self.lock:
            self.pending = {k:v for k,v in self.pending.items() if v["expires"] > monotonic()}
            old = self.pending.get(token)
            if old:
                if ids != old["ids"] or "results" not in old:
                    raise ValueError("이미 접수된 요청입니다.")
                return old["results"]
            if len(self.pending) >= 256:
                raise ValueError("잠시 후 재시도하세요.")
            with closing(self.manager.connect()) as db:
                db.execute("BEGIN")
                if db.execute("SELECT 1 FROM batches WHERE token=?", (token,)).fetchone():
                    raise ValueError("이미 저장한 요청입니다.")
                bases = {i:self.baseline(db,i) for i in ids}
            entry = dict(ids=ids, bases=bases, expires=monotonic()+900)
            self.pending[token] = entry
        results = []
        for i in ids:
            with self.lock:
                if self.pending.get(token) is not entry:
                    return []
            results.append(self.observe(i, bases[i]))
        with self.lock:
            if self.pending.get(token) is not entry:
                return []
            entry["results"] = results
        return results

    def cancel(self, token):
        with self.lock:
            self.pending.pop(token, None)

    def confirm(self, token):
        with self.lock, self.manager.writer(), batch_reader(self.batch_db), closing(self.manager.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM batches WHERE token=?", (token,)).fetchone():
                return 0
            entry = self.pending.get(token)
            if not entry or entry["expires"] <= monotonic() or "results" not in entry:
                raise ValueError("미리보기를 다시 조회하세요.")
            selected = [self.target(db, i) for i in entry["ids"]]
            batches = snapshot(self.batch_db, [row for row, _ in selected], saving=True)
            for row, pair in selected:
                i = row["id"]
                if self.revision(db, i, pair, batches[i]) != entry["bases"][i]["revision"]:
                    raise ValueError("기준값이 변경되었습니다. 다시 조회하세요.")
            changed = [r for r in entry["results"] if r["changes"]]
            if changed:
                db.execute("INSERT INTO batches VALUES(?)", (token,))
                for r in changed:
                    saved_at = datetime.now(KST).isoformat()
                    self.manager.record(db,r["id"],token,saved_at,"manual",dict(r, confirmed_at=saved_at))
            del self.pending[token]
            return len(changed)
