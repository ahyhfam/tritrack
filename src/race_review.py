"""Field evidence shared by the scheduler and the registry review form."""

from contextlib import closing
from datetime import datetime
from hashlib import sha256
import json

from .cherry_source import KST
from .race_fields import gaps, instant

LABELS = {"event_start": "대회일자", "start": "접수 시작일", "close": "접수 마감일", "fee": "참가비"}
TYPO, BUG, HOLD = "주최 측 오기입", "배치 오류", "판단 보류"


def digest(value):
    return sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def valid_choice(edition, course, row, field, value):
    candidate = dict(row, **{field: value})
    if field in gaps(edition, {course: candidate}).get(course, set()):
        return False
    start, close = (instant(candidate.get(k)) for k in ("start", "close"))
    return field not in ("start", "close") or not (start and close and start > close)


def reconcile(db, registry, target, edition, rows, reason):
    from .race_enrollment import connect

    db.execute("""CREATE TABLE IF NOT EXISTS review_items(target INTEGER, course TEXT, field TEXT,
               payload TEXT, PRIMARY KEY(target,course,field))""")
    prior = {
        (c, f): json.loads(p)
        for c, f, p in db.execute("SELECT course,field,payload FROM review_items WHERE target=?", (target,))
    }
    if not edition:
        return reason
    with closing(connect(registry, "ro")) as web:
        has_decisions = web.execute("SELECT 1 FROM sqlite_master WHERE name='review_decisions'").fetchone()
        for course, row in rows.items():
            comparisons = row.pop("comparisons", {})
            for field in LABELS:
                old = prior.get((course, field))
                proofs = comparisons.get(field, [])
                if not proofs and not old:
                    continue
                first = (
                    dict(url=row["evidence"][field]["url"], value=row.get(field))
                    if field in row.get("evidence", {})
                    else None
                )
                unique = {(p["url"], p["value"]): p for p in proofs}
                candidates = ([first] if first else []) + sorted(
                    unique.values(), key=lambda p: (p["url"], str(p["value"]))
                )
                values = [p["value"] for p in candidates]
                invalid_order = any(
                    instant(v) and not valid_choice(edition, course, row, field, v) for v in values
                )
                if not old and first and len(set(values)) == 1 and None not in values and not invalid_order:
                    continue
                missing = not proofs or not first or None in values
                kind = (
                    "자료 누락"
                    if missing
                    else (
                        "값 불일치"
                        if len(set(values)) > 1
                        else "날짜 순서 오류" if invalid_order else "다시 확인 필요"
                    )
                )
                race = row.get("race")
                item = dict(
                    edition=edition,
                    course=course,
                    field=field,
                    kind=kind,
                    race=race,
                    candidates=candidates,
                    at=row.get("evidence", {}).get(field, {}).get("at"),
                )
                item["valid"] = [not missing and valid_choice(edition, course, row, field, v) for v in values]
                signature = digest([target, edition, course, field, kind, candidates, race, item["valid"]])
                generation = old.get("generation", 0) if old else 0
                if old and old.get("signature") != signature:
                    generation += 1
                item.update(signature=signature, generation=generation, key=digest([signature, generation]))
                decision = (
                    web.execute(
                        "SELECT action,choice,fingerprint FROM review_decisions WHERE target=? AND course=? AND field=? ORDER BY id DESC LIMIT 1",
                        (target, course, field),
                    ).fetchone()
                    if has_decisions
                    else None
                )
                item["status"] = "다시 확인 필요" if old and old["key"] != item["key"] else "확인 필요"
                if decision and decision[2] == item["key"]:
                    action, choice, _ = decision
                    if action == TYPO and choice is not None and item["valid"][choice]:
                        row[field] = values[choice]
                        row["evidence"][field]["url"] = candidates[choice]["url"]
                        item["status"] = "정상 · 수동 확인"
                    elif action == BUG:
                        item["status"] = "수집 로직 확인 필요"
                if item["status"] != "정상 · 수동 확인":
                    row.setdefault("field_status", {})[field] = "근거 불일치"
                else:
                    row.get("field_status", {}).pop(field, None)
                    if field == "event_start":
                        row.get("field_status", {}).pop("race",None)
                        if row.get("race") and row["race"][:10] != row["event_start"]:
                            row.pop("race")
                            row["evidence"].pop("race",None)
                db.execute(
                    "INSERT OR REPLACE INTO review_items VALUES(?,?,?,?)",
                    (target, course, field, json.dumps(item)),
                )
                row.setdefault("reviews", []).append(item)
    if any(course not in rows and item["edition"] == edition for (course, _), item in prior.items()):
        return "자료 누락·추출 실패"
    reviews = [i for row in rows.values() for i in row.get("reviews", [])]
    open_items = [i for i in reviews if i["status"] != "정상 · 수동 확인"]
    if open_items:
        first = open_items[0]
        return f"{first['course']} {LABELS[first['field']]} {first['kind']}"
    if (
        reviews
        and not gaps(edition, rows)
        and not any(r.get("field_status") for r in rows.values())
        and reason == "종목별 보완 근거 불일치"
    ):
        return ""
    return reason


def decide(manager, path, data):
    from .race_batch_view import snapshot
    from .race_manual import batch_reader

    with manager.writer(), batch_reader(path), closing(manager.connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        # 261208TT001U_FIX03: 검토 저장 직전에 삭제된 등록을 배제한다.
        target = db.execute("SELECT * FROM targets WHERE is_deleted='N' AND id=? AND active=1", (data["target"],)).fetchone()
        if not target:
            raise ValueError("활성 대회를 확인하세요.")
        batch = snapshot(path, [target], saving=True)[target["id"]]
        items = [
            i for row in batch.get("observed", []) for i in row.get("reviews", []) if i["key"] == data["key"]
        ]
        if len(items) != 1:
            raise ValueError("비교 근거가 변경되었습니다. 다시 조회하세요.")
        item = items[0]
        current = db.execute(
            "SELECT MAX(id) FROM review_decisions WHERE target=? AND course=? AND field=?",
            (target["id"], item["course"], item["field"]),
        ).fetchone()[0]
        if data.get("revision") != current:
            raise ValueError("검토 이력이 변경되었습니다. 다시 조회하세요.")
        action, choice, reason = data["action"], data.get("choice"), data["reason"].strip()
        if action not in (TYPO, BUG, HOLD) or not 0 < len(reason) <= 1000:
            raise ValueError("판단과 사유를 입력하세요.")
        if action == TYPO:
            if type(choice) != int or not 0 <= choice < len(item["valid"]) or not item["valid"][choice]:
                raise ValueError("유효한 근거를 선택하세요.")
        elif choice is not None:
            raise ValueError("채택값을 비워 주세요.")
        db.execute(
            """INSERT INTO review_decisions(target,course,field,fingerprint,action,choice,reason,at,payload)
                    VALUES(?,?,?,?,?,?,?,?,?)""",
            (
                target["id"],
                item["course"],
                item["field"],
                item["key"],
                action,
                choice,
                reason,
                datetime.now(KST).isoformat(),
                json.dumps(item),
            ),
        )
        return True


def apply_history(target):
    from .race_manual import resolved

    history = [h for h in target["history"] if h["mode"] == "manual"]
    latest = {}
    for decision in target["review_history"]:
        latest.setdefault((decision["course"], decision["field"]), decision)
        if decision["action"] == TYPO:
            proof = decision["selected"]
            change = dict(
                course=decision["course"], field=decision["field"], after=proof["value"], source=proof["url"]
            )
            history.append(dict(edition=decision["edition"], changes=[change], confirmed_at=decision["at"]))
    history.sort(key=lambda h: h.get("confirmed_at", h.get("at", "")), reverse=True)
    target["confirmed"] = resolved(target["production"], history)
    for row in target["production"].get("observed", []):
        for item in row["reviews"]:
            decision = latest.get((item["course"], item["field"]))
            item["revision"] = decision["id"] if decision else None
            if decision and decision["key"] == item["key"]:
                item["status"] = {TYPO: "정상 · 수동 확인", BUG: "수집 로직 확인 필요", HOLD: "확인 필요"}[
                    decision["action"]
                ]
                item["reason"] = decision["reason"]
