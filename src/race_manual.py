"""Read-only collection previews and transactional web confirmations."""
from contextlib import closing
from datetime import datetime
import json
from threading import Lock
from time import monotonic
from uuid import UUID

from .cherry_source import KST
from .race_batch_view import courses, snapshot
from .race_fields import gaps
from .race_plans import PLANS
from .tritrack import PAIRS
from .tritrack_public import public_snapshot
from .tritrack_sources import Pending

FIELDS = ("race", "event_start", "event_end", "start", "close", "fee")


class Manual:
    def __init__(self, manager, batch_db, collector=public_snapshot):
        self.manager = manager
        self.batch_db = batch_db
        self.collector = collector
        self.lock = Lock()
        self.pending = {}

    def baseline(self, db, target):
        row = db.execute("SELECT * FROM targets WHERE id=?", (target,)).fetchone()
        if not row or not row["active"]:
            raise ValueError("활성 대회를 다시 선택하세요.")
        pair = self.manager.source(row["guide"], row["notice"])
        if pair not in PAIRS:
            raise ValueError("승인된 수집기가 없는 대회입니다.")
        batch = snapshot(self.batch_db, [row])[target]
        if self.batch_db and batch["status"] in ("조회 불가", "등록 정보 변경"):
            raise ValueError("운영 기준값 확인 후 재조회하세요.")
        history = db.execute("SELECT id,at,result FROM history WHERE target=? AND mode='manual' ORDER BY id DESC LIMIT 1",
                             (target,)).fetchone()
        manual = json.loads(history["result"]) if history else {}
        return dict(pair=pair, batch=batch.get("confirmed", []), edition=batch.get("edition"),
                    manual=manual, revision=history["id"] if history else None)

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
            if edition < max(base["edition"] or 0, previous.get("edition") or 0):
                result["status"] = "회차 불일치"
                return result
            confirmed = {r["course"]:dict(r) for r in base["batch"] if base["edition"] == edition}
            if previous.get("edition") == edition:
                for course, fields in previous["values"].items():
                    confirmed.setdefault(course, {}).update(fields)
            values = {course:dict(fields) for course, fields in previous.get("values", {}).items()
                      if previous.get("edition") == edition}
            missing = gaps(edition, rows)
            for (course, raw), observed in zip(rows.items(), result["observed"]):
                invalid = missing.get(course, set())
                if "course" in invalid or observed["course"] == "미확인":
                    result["issues"].append(course+" · 코스 확인 필요")
                    continue
                for field in FIELDS:
                    value = observed[field]
                    before = confirmed.get(course, {}).get(field)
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
        with self.lock, self.manager.writer(), closing(self.manager.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT 1 FROM batches WHERE token=?", (token,)).fetchone():
                return 0
            entry = self.pending.get(token)
            if not entry or entry["expires"] <= monotonic() or "results" not in entry:
                raise ValueError("미리보기를 다시 조회하세요.")
            for i, base in entry["bases"].items():
                if self.baseline(db,i) != base:
                    raise ValueError("기준값이 변경되었습니다. 다시 조회하세요.")
            changed = [r for r in entry["results"] if r["changes"]]
            if changed:
                db.execute("INSERT INTO batches VALUES(?)", (token,))
                for r in changed:
                    self.manager.record(db,r["id"],token,r["at"],"manual",r)
            del self.pending[token]
            return len(changed)
