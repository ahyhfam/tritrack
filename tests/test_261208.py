from contextlib import closing
from datetime import datetime
import json
import sqlite3

import pytest

from src.cherry_source import KST
from src.instagram import collect, combine
from src.race_manager import instagram_profile, Manager
from src.race_messages import render
from src.race_plans import SOURCES
from src.tritrack import main
from src.tritrack_public import public_snapshot

PROFILE = "https://www.instagram.com/organizer"
NAME = "고양특례시하프마라톤"


@pytest.mark.parametrize(
    "url",
    [
        "http://instagram.com/ok",
        "https://instagram.com.evil/ok",
        "https://instagram.com/p/abc",
        "https://instagram.com/reels",
        "https://name@instagram.com/ok",
    ],
)
def test_profile_reject(url):
    with pytest.raises(ValueError):
        instagram_profile(url)


def test_cli_past_and_mock_messages(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("src.race_manager.resolve_public", lambda url: None)
    monkeypatch.setenv("TRITRACK_APPROVED_PRODUCTION_CHANNEL", "CFAKE")
    monkeypatch.setenv("TRITRACK_APPROVED_TEST_CHANNEL", "CTEST")
    monkeypatch.setenv("TRITRACK_SLACK_BOT_TOKEN", "unused")
    monkeypatch.setattr("src.instagram.media_page", lambda *_: ([], None))
    registry = Manager(tmp_path / "web")
    key = registry.save(NAME, *SOURCES[NAME], True, instagram=PROFILE + "/?igsh=test")
    registry.save(NAME, *SOURCES[NAME], True, target=key)
    assert registry.view()[0]["instagram"] == PROFILE
    args = ["--production-db", str(tmp_path / "batch"), "--live"]
    main(args + ["--import-targets", str(registry.path)])
    args += ["--registry-db", str(registry.path), "--send-slack", "CFAKE"]
    messages = []

    def transport(channel, event, token):
        messages.append(render(event))
        return "success"

    def run(collector):
        main(args, collector, transport)
        return json.loads(capsys.readouterr().out)

    capsys.readouterr()
    past = run(lambda *_: public_snapshot(NAME, False))["targets"][0]
    assert past["active"] and past["verified"][0]["edition"] == 2026
    assert len(messages) == 1 and "배치 오류" in messages[0]  # 공식 접수처 fixture의 HTTP 403
    registry.save(NAME, *SOURCES[NAME], True, target=key, sport="마라톤")
    messages.clear()
    row = dict(
        race="2099-04-04T09:00:00+09:00",
        start="2098-12-01T09:00:00+09:00",
        close="2099-02-01T09:00:00+09:00",
        fee=1000,
    )

    def fixture(*_):
        return 2099, {"하프": dict(row)}, ""

    for changes in (
        {},
        {"race": "2099-04-05T09:00:00+09:00"},
        {"start": "2098-12-02T09:00:00+09:00"},
        {"race": "2099-04-06T09:00:00+09:00", "close": "2099-02-02T09:00:00+09:00"},
    ):
        row.update(changes)
        run(fixture)
    row["fee"] = 2000
    run(fixture)
    run(fixture)
    assert len(messages) == 4
    assert (
        "[대회일자]" in messages[0]
        and "요일" in messages[0]
        and "[접수방식]" in messages[0]
    )
    assert ["대회일자 변경" in m for m in messages[1:]] == [True, False, True]
    assert ["접수기간 변경" in m for m in messages[1:]] == [False, True, True]
    row["field_status"] = {"race": "근거 불일치"}
    run(fixture)
    assert len(messages) == 4

    def error(*_):
        raise TimeoutError("secret")

    result = run(error)
    run(error)
    assert len(messages) == 5 and "secret" not in messages[-1]
    assert result["previews"][-1]["실행ID"] in messages[-1]
    assert len(result["targets"][0]["verified"]) == 2


def test_incremental_and_caption():
    db = sqlite3.connect(":memory:")
    at = "2026-12-08T12:00:00+09:00"

    def post(i, text, when=at):
        return dict(
            id=str(i),
            username="organizer",
            caption=text,
            timestamp=when,
            permalink=f"https://www.instagram.com/p/A{i}/",
        )

    caption = "제33회 경주벚꽃마라톤 공식 안내\n대회일자: 2027년 4월 4일\n하프 접수 시작: 2026년 12월 29일 10시"
    calls = []

    def scan(stored, sufficient, fetch, stamp=at):
        return collect(
            db, 1, "경주벚꽃마라톤", PROFILE, stored, sufficient, stamp, fetch
        )

    def fetch(profile, lo, hi, cursor, limit):
        calls.append((lo, hi, cursor, limit))
        return [post(3, "후기"), post(2, caption), post(1, caption)], None

    assert scan(False, True, fetch) is None and not calls
    edition, rows = scan(False, False, fetch)
    assert edition == 33 and rows["하프"]["event_start"] == "2027-04-04"
    assert db.execute("SELECT COUNT(*) FROM ig_posts").fetchone()[0] == 2
    assert calls[0][0] == int(datetime(2025, 12, 8, 12, tzinfo=KST).timestamp())
    web = {
        "하프": {
            "race": "2027-04-04T08:00:00+09:00",
            "start": "2026-12-30T10:00:00+09:00",
        }
    }
    _, merged, _ = combine(33, web, "", (edition, rows))
    assert merged["하프"]["field_status"] == {"start": "근거 불일치"}

    def partial(profile, lo, hi, cursor, limit):
        calls.append((lo, hi, cursor, limit))
        return [post(2, caption)], "next"

    later = "2026-12-11T09:00:00+09:00"
    scan(True, True, partial, later)
    assert calls[-1][0] == calls[0][1]

    def fail(*args):
        raise TimeoutError

    scan(True, True, fail, later)
    scan(True, True, fetch, later)
    assert calls[-1][2] == "next"
    assert db.execute("SELECT COUNT(*) FROM ig_posts").fetchone()[0] == 3
    db.execute("DELETE FROM ig_scan")
    scan(True, True, fetch)
    assert calls[-1][0] == int(datetime(2026, 12, 8, tzinfo=KST).timestamp())


def test_first_scan_hard_cap_and_pinned():
    db = sqlite3.connect(":memory:")
    stamp = "2026-12-08T12:00:00+09:00"
    calls = []

    def page(profile, lo, hi, cursor, limit):
        calls.append((cursor, limit))
        start = int(cursor or 0)
        posts = [
            dict(id=str(i), timestamp=stamp, username="organizer", caption="후기")
            for i in range(start, start + limit // 2 if not cursor else start + limit)
        ]
        posts[0]["timestamp"] = "2020-01-01T00:00:00+09:00"
        return posts, str(start + len(posts))

    for _ in range(2):
        collect(db, 1, NAME, PROFILE, False, False, stamp, page)
    assert calls == [(None, 30), ("15", 15)]
    completed, cursor, boundary = db.execute("SELECT completed,cursor,bounded_at FROM ig_scan").fetchone()
    assert (
        completed is None and boundary == int(datetime.fromisoformat(stamp).timestamp()) and cursor is None
    )


def test_legacy_profile_migration(tmp_path, monkeypatch):
    path = tmp_path / "registry"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            """CREATE TABLE targets(id INTEGER PRIMARY KEY,name,guide,notice,active,UNIQUE(guide,notice))"""
        )
        db.execute("INSERT INTO targets VALUES(11,?,?,?,1)", (NAME, *SOURCES[NAME]))
        db.execute(
            "CREATE TABLE history(id INTEGER PRIMARY KEY,target,token,at,mode,result)"
        )
        db.execute(
            "INSERT INTO history VALUES(1,11,'original','2026-01-01','fixture','{}')"
        )
    manager = Manager(path)
    (target,) = manager.view()
    assert (
        target["id"] == 11
        and target["instagram"] is None
        and target["history"][0]["at"] == "2026-01-01"
    )


def test_authorized_caption_through_web_and_batch(tmp_path, monkeypatch):
    from uuid import uuid4
    from src.race_batch_view import snapshot
    from src.race_manual import Manual
    from src.race_enrollment import eligible
    from src.tritrack import setup, batch
    from src import instagram

    monkeypatch.setattr("src.race_manager.resolve_public", lambda url: None)
    registry = Manager(tmp_path / "web")
    key = registry.save(NAME, *SOURCES[NAME], True, instagram=PROFILE)
    batch_path = tmp_path / "dedicated"
    (tmp_path / "dedicated.lock").touch()

    def down(*args):
        raise TimeoutError

    def page(profile, lo, hi, cursor, limit):
        return [
            dict(
                id="77",
                username="organizer",
                caption="2099 고양특례시하프마라톤 개최 안내\n대회일자: 2099-05-02",
                permalink="https://www.instagram.com/p/notice77/",
                timestamp=datetime.fromtimestamp(hi, KST).isoformat(),
            )
        ], None

    monkeypatch.setattr(instagram, "media_page", page)
    with closing(sqlite3.connect(batch_path)) as db:
        setup(db, "production", [(key, NAME, 1, *SOURCES[NAME])])
        manual = Manual(registry, batch_path, down)
        token = str(uuid4())
        (preview,) = manual.preview([key], token)
        assert preview["edition"] == 2099 and preview["changes"]
        assert manual.confirm(token) == 1
        for _ in range(2):
            batch(db, True, down, channel="CFAKE", targets=eligible(registry.path, db))
        messages = [
            render(json.loads(r[0])) for r in db.execute("SELECT message FROM previews")
        ]
        assert len(messages) == 1
        assert all("최초 등록" not in m for m in messages)
        assert sum("TimeoutError" in m for m in messages) == 1
        details = snapshot(batch_path, registry.view())[key]
        assert details["confirmed"][0]["event_start"] == "2099-05-02"
        assert details["confirmed"][0]["race"] is None
    with closing(registry.connect()) as db:
        assert db.execute("SELECT COUNT(*) FROM ig_posts").fetchone()[0] == 1


def test_meta_permission_failure_retains_range():
    from urllib.error import HTTPError

    with closing(sqlite3.connect(":memory:")) as db:

        def denied(*args):
            raise HTTPError("https://graph.instagram.com/", 403, "Forbidden", {}, None)

        stamp = "2026-12-08T12:00:00+09:00"
        collect(db, 1, NAME, PROFILE, True, False, stamp, denied)
        checkpoint = db.execute("SELECT completed,lo,hi,status FROM ig_scan").fetchone()
        assert checkpoint[0] is None and checkpoint[3] == "공식 API 권한 필요"

        def recovered(profile, lo, hi, cursor, limit):
            assert (lo, hi) == checkpoint[1:3]
            return [], None

        collect(
            db, 1, NAME, PROFILE, True, False, "2026-12-10T12:00:00+09:00", recovered
        )
        assert (
            db.execute("SELECT completed FROM ig_scan").fetchone()[0] == checkpoint[2]
        )


def test_slack_field_order():
    from src.tritrack_slack import representative
    import re

    for kind, fields in [
        ("registration", ["대회명", "대회일자", "접수기간", "접수방식", "출처"]),
        ("date-change", ["대회명", "변경내용", "변경전", "변경후", "출처"]),
        ("error", ["발생시각", "대회명", "단계", "유형", "실행ID"]),
    ]:
        text = render(representative(kind))
        assert re.findall(r"\n\n\[([^\]]+)\]\n", text) == fields
