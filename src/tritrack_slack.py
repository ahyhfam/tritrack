"""격리 fixture DB에서 대표 Slack 테스트 메시지를 수동으로 한 번 발송한다."""
import argparse
from contextlib import closing
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import re
import sqlite3
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from .cherry_source import KST, NoRedirect
from .tritrack import APP_ID, SOURCES, batch, encode, setup

# 261205TT005U_FIX01: 날짜 변경도 격리된 수동 테스트 이벤트로 선택한다.
KINDS = ("registration", "error", "date-change")


def representative(kind):
    name = "경주벚꽃마라톤"
    with closing(sqlite3.connect(":memory:")) as db:
        setup(db, "fixture", [(1, name, 1, *SOURCES[name])])
        # 261205TT005U_FIX01: 같은 fixture 회차의 합성 날짜 이동을 실제 배치 경로에서 검증한다.
        if kind in ("registration", "date-change"):
            batch(db, False, now=datetime(2025, 1, 1, tzinfo=KST))
            if kind == "date-change":
                from datetime import timedelta
                from .tritrack_sources import snapshot

                def shifted(adapter, live):
                    edition, rows, reason = snapshot(adapter, False)
                    for row in rows.values():
                        row["race"] = (datetime.fromisoformat(row["race"]) + timedelta(days=1)).isoformat()
                    return edition, rows, reason
                batch(db, False, shifted, now=datetime(2025, 1, 1, tzinfo=KST))
        else:
            def controlled_error(*args):
                raise TimeoutError()
            batch(db, False, controlled_error)
        return json.loads(db.execute("SELECT message FROM previews ORDER BY rowid DESC LIMIT 1").fetchone()[0])


def slack(channel, event, token):
    payload = dict(channel=channel, text=event["title"] + "\n" + encode(
        {k: v for k, v in event.items() if k != "title"}), mrkdwn=False,
        unfurl_links=False, unfurl_media=False)
    request = Request("https://slack.com/api/chat.postMessage", data=encode(payload).encode(),
                      headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"})
    try:
        with build_opener(ProxyHandler({}), NoRedirect()).open(request, timeout=8) as response:
            result = json.loads(response.read(65536))
    except HTTPError as exc:
        return "failed" if exc.code in (400, 401, 403, 404, 429) else "unknown"
    if result.get("ok") is True and result.get("channel") == channel and result.get("ts"):
        return "success"
    if result.get("ok") is False and result.get("error") in (
        "invalid_auth", "not_authed", "account_inactive", "channel_not_found", "not_in_channel",
        "missing_scope", "is_archived", "invalid_arguments", "ratelimited"):
        return "failed"
    return "unknown"


def send(path, kind, test_mode, channel, transport=slack):
    approved = os.environ.get("TRITRACK_APPROVED_TEST_CHANNEL")
    token = os.environ.get("TRITRACK_SLACK_BOT_TOKEN")
    if (not test_mode or kind not in KINDS or not re.fullmatch(r"C[A-Z0-9]+", channel or "")
            or approved != channel or channel == os.environ.get("TRITRACK_APPROVED_PRODUCTION_CHANNEL") or not token):
        raise ValueError("테스트 모드·승인 채널 ID·봇 토큰 설정을 확인하세요.")
    path = path.resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=rw", uri=True)) as db:
        if (db.execute("PRAGMA application_id").fetchone()[0] != APP_ID or
                db.execute("SELECT mode FROM settings").fetchone() != ("fixture",)):
            raise ValueError("fixture 전용 미리보기 DB를 지정하세요.")
        with open(str(path) + ".lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with db:
                db.execute("BEGIN IMMEDIATE")
                db.execute("""CREATE TABLE IF NOT EXISTS test_deliveries(
                    kind TEXT PRIMARY KEY, channel TEXT, at TEXT, event TEXT, outcome TEXT)""")
                existing = db.execute("SELECT outcome FROM test_deliveries WHERE kind=?", (kind,)).fetchone()
                if existing:
                    return existing[0]
                event = representative(kind)
                db.execute("INSERT INTO test_deliveries VALUES(?,?,?,?,?)",
                           (kind, channel, datetime.now(KST).isoformat(), encode(event), "unknown"))
            try:
                outcome = transport(channel, event, token)
            except Exception:
                outcome = "unknown"
            if outcome not in ("success", "failed", "unknown"):
                outcome = "unknown"
            with db:
                db.execute("UPDATE test_deliveries SET outcome=? WHERE kind=?", (outcome, kind))
            return outcome


def main(argv=None, transport=slack):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, required=True)
    parser.add_argument("--event", choices=KINDS, required=True)
    parser.add_argument("--test-mode", action="store_true")
    parser.add_argument("--channel", required=True)
    args = parser.parse_args(argv)
    try:
        result = send(args.db, args.event, args.test_mode, args.channel, transport)
    except (OSError, ValueError, sqlite3.Error):
        parser.exit(2, "발송 준비 실패: 모드·채널·환경 설정·fixture DB·실행 잠금을 확인하세요.\n")
    print(result)
    return int(result != "success")


if __name__ == "__main__":
    raise SystemExit(main())
