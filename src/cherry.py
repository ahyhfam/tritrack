"""Manual Gyeongju cherry marathon collection. Defaults to offline fixtures."""
import argparse
from contextlib import closing
from datetime import datetime
from http.client import HTTPException
import json
from pathlib import Path
import sqlite3
import sys

from .cherry_source import GUIDE, KST, LIST, collect, detail_number, fetch

SOURCE = "cherrymarathon.co.kr/gyeongju"
FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/cherry"


def fixture_reader(directory):
    def load(url):
        filename = {GUIDE: "guide.html", LIST: "list.html"}.get(url)
        if not filename:
            number = detail_number(url)
            if not number:
                raise ValueError("허용되지 않은 fixture")
            filename = f"notice-{number}.html"
        return (directory / filename).read_text(encoding="utf-8")
    return load


def run(db_path, load, now=None):
    now = (now or datetime.now(KST)).astimezone(KST).isoformat()
    try:
        edition, rows, issues = collect(load)
    except (OSError, ValueError, HTTPException) as exc:
        return dict(status="failed", error=str(exc), candidates=[])
    if not rows:
        return dict(status="empty", candidates=[])
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        return store(db, SOURCE, now, edition, rows, issues)


def store(db, source, now, edition, rows, issues):
    """Apply a snapshot inside the caller's transaction."""
    candidates, review = [], []
    db.execute("""CREATE TABLE IF NOT EXISTS races(
        source_id TEXT, edition INTEGER, course TEXT, details TEXT NOT NULL,
        source_url TEXT NOT NULL, collected_at TEXT NOT NULL,
        PRIMARY KEY(source_id, edition, course))""")
    db.execute("""CREATE TABLE IF NOT EXISTS reviews(
        source_id TEXT, edition TEXT, course TEXT, source_url TEXT, reason TEXT, collected_at TEXT,
        PRIMARY KEY(source_id, edition, course, source_url, reason))""")
    old = {c: json.loads(details) for c, details in db.execute(
        "SELECT course,details FROM races WHERE source_id=? AND edition=?", (source, edition))}
    added = {}
    for course, row in rows.items():
        if issues[course]:
            for url, reason in issues[course]:
                db.execute("INSERT OR IGNORE INTO reviews VALUES(?,?,?,?,?,?)",
                           (source, str(edition or "?"), course, url, reason, now))
                review.append(dict(edition=edition, course=course, source=url, reason=reason))
            continue
        previous = old.get(course)
        if previous == row:
            continue
        db.execute("""INSERT INTO races VALUES(?,?,?,?,?,?) ON CONFLICT(source_id,edition,course)
                    DO UPDATE SET details=excluded.details, source_url=excluded.source_url,
                    collected_at=excluded.collected_at""",
                   (source, edition, course, json.dumps(row, ensure_ascii=False), GUIDE, now))
        if row["race"] <= now:
            continue
        if not old:
            added[course] = row
        else:
            changes = {key: {"before": (previous or {}).get(key), "after": value}
                       for key, value in row.items() if (previous or {}).get(key) != value}
            candidates.append(dict(kind="changed", edition=edition, course=course, changes=changes, source=GUIDE))
    if added:
        candidates.append(dict(kind="new", edition=edition, before=None, after=added, source=GUIDE))
    return dict(status="review" if review else "ok", candidates=candidates, review=review)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group()
    source.add_argument("--fixture", type=Path, default=FIXTURE)
    source.add_argument("--live", action="store_true")
    parser.add_argument("--db", type=Path)
    args = parser.parse_args()
    db = args.db or Path.home() / ".tritrack-collector" / ("cherry-live.sqlite" if args.live else "cherry-fixture.sqlite")
    result = run(db, fetch if args.live else fixture_reader(args.fixture))
    print(json.dumps(result, ensure_ascii=False))
    return int(result["status"] == "failed")


if __name__ == "__main__":
    sys.exit(main())
