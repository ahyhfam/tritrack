"""Transactional delivery state for dedicated manual live batches."""
from datetime import datetime
import json
import os
import re

from .cherry_source import KST

PRODUCTION_ID = 0x54543036


def create_queue(db):
    db.execute("""CREATE TABLE deliveries(
        event_id INTEGER PRIMARY KEY, outcome TEXT NOT NULL DEFAULT 'pending',
        channel TEXT, attempted_at TEXT)""")
    db.execute("""CREATE TRIGGER enqueue_delivery AFTER INSERT ON previews BEGIN
        INSERT INTO deliveries(event_id) VALUES(NEW.rowid);
        END""")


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
        JOIN previews ON previews.rowid=event_id WHERE outcome='pending' ORDER BY event_id""").fetchall()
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
        if result in ("success", "failed"):
            with db:
                db.execute("UPDATE deliveries SET outcome=? WHERE event_id=?", (result, event_id))
