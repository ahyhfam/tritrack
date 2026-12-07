"""Read official capacity evidence for the displayed, confirmed edition."""
from contextlib import closing
import json
import sqlite3

from .race_batch_view import PLANS_BY_PAIR, safe_source
from .race_plans import SourcePlan


def add_capacities(path, targets):
    targets = [t for t in targets if t["production"].get("edition")]
    if not path or not targets:
        return
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        for target in targets:
            edition = target["confirmed"]["edition"]
            if not edition or target["production"].get("edition") != edition:
                continue
            pair = target["guide"], target["notice"]
            plan = PLANS_BY_PAIR.get(pair) or SourcePlan(pair, "", "", (), 0)
            row = db.execute("""SELECT e.details FROM editions e JOIN targets t ON t.id=e.target
                WHERE t.id=? AND t.guide=? AND t.notice=? AND e.edition=?""", (target["id"], *pair, edition)).fetchone()
            if row:
                for course, raw in json.loads(row[0]).items():
                    capacity = raw.get("capacity")
                    proof = raw.get("evidence", {}).get("capacity") or {}
                    source = safe_source(proof.get("url"), plan)
                    if (type(capacity) is int and capacity > 0 and source and
                            course in target["confirmed"]["rows"] and not raw.get("field_status", {}).get("capacity")):
                        target["confirmed"]["rows"][course]["capacity"] = dict(value=capacity,source=source)
