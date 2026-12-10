from contextlib import closing
from datetime import datetime
import json
from pathlib import Path
from shutil import which
import sqlite3
from threading import Thread
from http.server import ThreadingHTTPServer
from uuid import uuid4

import pytest

from src.cherry_source import KST
from src.race_enrollment import eligible
from src.race_manager import Manager
from src.race_manual import Manual
from src.race_records import Records
from src.race_web import handler
from src.race_batch_view import snapshot
from src.tritrack import setup, batch
from src.tritrack_delivery import deliver

NAME = "안양천 장미꽃 축제 마라톤"
PAIR = ("https://roserun.kr/info/", "https://roserun.kr/notices/")
GUIDE = (Path(__file__).resolve().parents[1] / "fixtures/rose-guide.html").read_text()
NOW = datetime(2026, 12, 8, tzinfo=KST)


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr("src.race_manager.resolve_public", lambda _: None)
    manager = Manager(tmp_path / "web")
    target = manager.save(NAME, *PAIR, True)
    path = tmp_path / "batch"
    Path(str(path) + ".lock").touch()
    pages = dict(zip(PAIR, (GUIDE, "공지 없음")))
    monkeypatch.setattr("src.public_http.PublicReader", lambda: pages.__getitem__)
    with closing(sqlite3.connect(path)) as db:
        setup(db, "production", [])

        def run():
            schedule = eligible(manager.path, db)
            batch(db, True, now=NOW, targets=schedule, channel="CFAKE")
            return schedule

        yield manager, path, db, target, pages, run


def events(db):
    return [
        json.loads(m)
        for m, in db.execute("SELECT message FROM previews ORDER BY rowid")
    ]


def test_lifecycle(env):
    manager, path, db, target, pages, run = env
    pages[PAIR[0]] = GUIDE.replace("제2회 ", "")
    run()
    event, details = db.execute("SELECT edition,details FROM editions").fetchone()
    rows = json.loads(details)
    assert (
        rows["공통"]["event_start"] == "2027-05-22"
        and rows["공통"]["close"] == "2027-05-16"
    )
    assert not rows["공통"].get("start") and set(rows) == {
        "공통",
        "하프",
        "10km",
        "5km",
    }
    assert not rows["하프"].get("close")
    records = Records(manager)
    records.application(
        dict(id=target, edition=event, guide=PAIR[0], notice=PAIR[1], applied=True)
    )
    pages[PAIR[0]] = GUIDE
    run()
    assert len(events(db)) == 1 and db.execute(
        "SELECT edition FROM editions"
    ).fetchall() == [(event,)]
    assert (target, event, *PAIR) in records.applied()
    pages[PAIR[0]] = GUIDE.replace("2027년 5월 22일", "2028년 1월 2일").replace(
        "2027년 5월 16일", "2027년 12월 16일"
    )
    run()
    assert (
        len(events(db)) == 2
        and events(db)[-1]["변경내용"] == "- 대회일자 변경\n- 접수기간 변경"
    )
    assert db.execute("SELECT edition FROM editions").fetchone() == (event,)
    pages[PAIR[0]] = (
        pages[PAIR[0]].replace("제2회", "제3회").replace("1월 2일", "10월 2일")
    )
    run()
    run()
    assert len(events(db)) == 3 and db.execute(
        "SELECT count(*) FROM editions"
    ).fetchone() == (2,)


def test_field_conflict_and_history(env):
    manager, path, db, target, pages, run = env
    run()
    pages[PAIR[1]] = GUIDE.replace("5월 16일", "5월 17일")
    run()
    observed = json.loads(db.execute("SELECT observed FROM targets").fetchone()[0])[
        "공통"
    ]
    assert observed["event_start"] == "2027-05-22" and "close" not in observed
    assert {v["url"] for v in observed["conflict_sources"]["close"]} == set(PAIR)
    assert (
        json.loads(db.execute("SELECT details FROM editions").fetchone()[0])["공통"][
            "close"
        ]
        == "2027-05-16"
    )
    pages[PAIR[1]] = GUIDE.replace("5월 22일", "5월 21일").replace(
        "2027년 5월 16일", "2027년 5월 18일"
    )
    pages[PAIR[0]] = GUIDE.replace("2027년 5월 16일", "2027년 5월 18일")
    run()
    row = json.loads(db.execute("SELECT details FROM editions").fetchone()[0])["공통"]
    assert (row["event_start"], row["close"]) == ("2027-05-22", "2027-05-18")
    pages[PAIR[1]] = "공지 없음"
    pages[PAIR[0]] = GUIDE.replace("2027년 5월 16일", "5월 16일")
    run()
    assert (
        json.loads(db.execute("SELECT details FROM editions").fetchone()[0])["공통"][
            "close"
        ]
        == "2027-05-18"
    )


def test_delete_reregister(env):
    manager, path, db, target, pages, run = env
    schedule = run()
    manual = Manual(manager, path)
    token = str(uuid4())
    manual.preview([target], token)
    manager.delete(target)
    with pytest.raises(ValueError):
        manual.confirm(token)
    deliver(
        db,
        "CFAKE",
        "mock",
        lambda *_: pytest.fail("deleted event sent"),
        schedule=schedule,
    )
    assert db.execute("SELECT outcome FROM deliveries").fetchone() == ("archived",)
    assert manager.view() == []
    batch(db, True, reader=lambda _: pytest.fail("deleted read"), targets=schedule)
    new = manager.save(NAME, *PAIR, True)
    assert new != target
    with pytest.raises(ValueError):
        manager.save(NAME, *PAIR, True)
    assert [r[0] for r in run()] == [new]
    run()
    assert [e["대상"] for e in events(db)] == [target, new]
    assert db.execute("SELECT guide FROM targets WHERE id=?", (target,)).fetchone() == (
        PAIR[0],
    )
    assert db.execute("SELECT count(*) FROM editions").fetchone() == (2,)
    with closing(manager.connect()) as web:
        assert [
            tuple(r)
            for r in web.execute("SELECT id,is_deleted FROM targets ORDER BY id")
        ] == [(target, "Y"), (new, "N")]


def test_legacy_deleted(tmp_path, monkeypatch):
    monkeypatch.setattr("src.race_manager.resolve_public", lambda _: None)
    path = tmp_path / "old"
    with closing(sqlite3.connect(path)) as db, db:
        db.execute(
            "CREATE TABLE targets(id INTEGER PRIMARY KEY,name,guide,notice,active,sport,instagram,UNIQUE(guide,notice))"
        )
        db.execute("INSERT INTO targets VALUES(7,?,?,?,0,NULL,NULL)", (NAME, *PAIR))
        db.execute("CREATE TABLE enrollment_deleted(target INTEGER PRIMARY KEY)")
        db.execute("INSERT INTO enrollment_deleted VALUES(7)")
    manager = Manager(path)
    assert not manager.view() and manager.save(NAME, *PAIR, True) > 7


def test_preview_browser(env):
    from playwright.sync_api import sync_playwright, expect

    manager, path, db, target, pages, run = env
    pages[PAIR[0]] = GUIDE.replace("제2회 ", "").replace(
        "<dt>참가종목</dt><dd>하프 · 10km · 5km</dd>", ""
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(manager, path)) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            with sync_playwright() as browser:
                b = browser.chromium.launch(executable_path=which("chromium"))
                page = b.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}")
                page.get_by_role("checkbox", name=NAME + " 선택").check()
                page.locator("#refresh").click()
                expect(page.locator("#observations")).to_contain_text("2027-05-16")
                page.locator("#cancelPreview").click()
                assert not manager.view()[0]["history"]
                page.locator("#refresh").click()
                page.locator("#confirmPreview").click()
                expect(page.locator("#message")).to_contain_text(
                    "1개 대회 수동 확인 저장"
                )
                page.get_by_role("link", name=NAME, exact=True).click()
                expect(page.locator("#details")).to_contain_text("운영 배치 결과")
                expect(page.locator("#details")).not_to_contain_text("수동 검증 지원")
                expect(page.locator("#details")).not_to_contain_text("2027-05-16 00:00")
                assert not events(db)
                b.close()
        finally:
            server.shutdown()
            thread.join()


def test_registration_without_event_date(env):
    manager, path, db, target, pages, run = env
    pages[PAIR[0]] = GUIDE.replace(
        "<dt>대회일시</dt><dd>2027년 5월 22일(토) 오전 9시 출발</dd>", ""
    )
    run()
    pages[PAIR[0]] = pages[PAIR[0]].replace("5월 16일", "5월 17일")
    run()
    row = json.loads(db.execute("SELECT details FROM editions").fetchone()[0])["공통"]
    assert row["close"] == "2027-05-16" and not row.get("event_start")
    assert [e["실패사유"] for e in events(db)] == ["대회일자 미확인"]
    assert manager.view()[0]["registration_failed"] == "Y"
