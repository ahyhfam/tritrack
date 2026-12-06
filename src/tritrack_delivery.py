"""Transactional delivery state for dedicated manual live batches."""
from datetime import datetime
import json
import os
import re

from .cherry_source import KST
from .observability import current_run

PRODUCTION_ID = 0x54543036


def create_queue(db):
    db.execute("""CREATE TABLE deliveries(
        event_id INTEGER PRIMARY KEY, outcome TEXT NOT NULL DEFAULT 'pending',
        channel TEXT, attempted_at TEXT)""")


def retire_legacy_queue(db):
    # Older pending rows carry no evidence of authorization at event creation.
    with db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DROP TRIGGER IF EXISTS enqueue_delivery")
        db.execute("UPDATE deliveries SET outcome='archived' WHERE outcome='pending' AND channel IS NULL")


def credentials(channel):
    approved = os.environ.get("TRITRACK_APPROVED_PRODUCTION_CHANNEL")
    test = os.environ.get("TRITRACK_APPROVED_TEST_CHANNEL")
    token = os.environ.get("TRITRACK_SLACK_BOT_TOKEN")
    if (not re.fullmatch(r"C[A-Z0-9]+", channel) or approved != channel
            or not re.fullmatch(r"C[A-Z0-9]+", test or "") or test == channel or not token):
        raise ValueError("운영·테스트 채널과 토큰 설정을 확인하세요.")
    return token


def deliver(db, channel, token, transport):
    """Caller holds the batch lock. Commit uncertainty before crossing the network."""
    if db.execute("PRAGMA application_id").fetchone()[0] != PRODUCTION_ID:
        raise ValueError("실수집 전용 DB를 지정하세요.")
    pending = db.execute("""SELECT event_id,message FROM deliveries
        JOIN previews ON previews.rowid=event_id WHERE outcome='pending' AND channel=? ORDER BY event_id""", (channel,)).fetchall()
    for event_id, message in pending:
        with db:
            claimed = db.execute("""UPDATE deliveries SET outcome='unknown',channel=?,attempted_at=?
                WHERE event_id=? AND outcome='pending'""",
                (channel, datetime.now(KST).isoformat(), event_id)).rowcount
        if not claimed:
            continue
        try:
            result = transport(channel, json.loads(message), token)
        except Exception:
            result = "unknown"
        run = current_run.get()
        if run and result != "success":
            run.delivery_failed = True
            run.emit("delivery_error", outcome="failed" if result == "failed" else "unknown")
        if result in ("success", "failed"):
            with db:
                db.execute("UPDATE deliveries SET outcome=? WHERE event_id=?", (result, event_id))
