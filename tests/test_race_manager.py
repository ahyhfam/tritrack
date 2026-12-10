from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import pytest

from src.cherry_source import GUIDE, LIST, collect
from src.race_manager import Busy, Manager
from tests.test_cherry import BASE, FUTURE, DETAIL, NOTICE, NOW
from datetime import datetime


@pytest.fixture(autouse=True)
def fixed_clock(monkeypatch):
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return NOW.astimezone(tz)
    monkeypatch.setattr("src.race_manager.datetime", Clock)


def token():
    return str(uuid4())


def test_selective_batch_and_partial_failure(tmp_path):
    calls = []
    failing = set()
    def adapter(n):
        def read(live):
            calls.append((n, live))
            if n in failing:
                raise TimeoutError("시간 초과")
            return collect(lambda url: FUTURE if url == GUIDE else "공지사항 총 0건")
        return read

    urls = [(f"https://test.invalid/{n}", LIST) for n in range(5)]
    app = Manager(tmp_path / "test.sqlite", adapters={u: adapter(n) for n,u in enumerate(urls[:4])})
    a,b,c,inactive,unsupported = [app.save(str(n), *u, n != 3) for n,u in enumerate(urls)]
    with pytest.raises(ValueError):
        app.refresh([], token())
    with pytest.raises(ValueError):
        app.refresh([inactive, unsupported], token())
    before = app.view()
    key = token()
    assert app.refresh([a,a,b,inactive,unsupported], key) == 2
    assert calls == [(0,False),(1,False)]
    with pytest.raises(Busy):
        app.refresh([a,b], key)
    first = app.view()
    failing.add(0)
    app.refresh([a,b], token())
    after = app.view()
    assert calls == [(0,False),(1,False)] * 2
    assert after[2:] == before[2:]
    assert after[0]["schedules"] == first[0]["schedules"]
    assert after[0]["history"][0]["status"] == "failed"
    assert after[1]["history"][0]["status"] == "ok"
    assert after[1]["history"][0]["candidates"] == []


def test_overlap_replay_and_restart(tmp_path):
    path = tmp_path / "test.sqlite"
    entered, release = Event(), Event()
    def read(live):
        entered.set()
        assert release.wait(5)
        return collect(lambda url: FUTURE if url == GUIDE else "공지사항 총 0건")
    adapters = {(GUIDE, LIST): read}
    app, second = Manager(path, adapters=adapters), Manager(path, adapters=adapters)
    i = app.save("경주", GUIDE, LIST, True)
    request = token()
    with ThreadPoolExecutor() as executor:
        job = executor.submit(app.refresh, [i], request)
        try:
            assert entered.wait(5)
            with pytest.raises(Busy):
                second.refresh([i], token())
        finally:
            release.set()
        assert job.result() == 1
    # Simulate loss of the HTTP response after commit and reopen the DB.
    restarted = Manager(path, adapters=adapters)
    with pytest.raises(Busy):
        restarted.refresh([i], request)
    [t] = restarted.view()
    assert len(t["history"]) == len(t["history"][0]["candidates"]) == 1
    with pytest.raises(ValueError):
        restarted.save("경주2", GUIDE, LIST, True)
    restarted.save("경주 수정", GUIDE, LIST, False, i)
    assert restarted.view()[0]["schedules"] == t["schedules"]


def test_statuses_changes_and_mode_isolation(tmp_path):
    listing = "공지사항 총 0건"
    pages = {GUIDE: BASE, LIST: listing, DETAIL: NOTICE}
    calls = []
    def read(live):
        calls.append(live)
        return collect(pages.__getitem__)
    app = Manager(tmp_path/"test.sqlite", adapters={(GUIDE,LIST):read})
    i = app.save("경주", GUIDE, LIST, True)
    def refresh(live=False):
        app.refresh([i],token(),live)
        return app.view()[0]["history"][0]
    assert refresh()["candidates"] == []
    pages[LIST] += f'<a href="{DETAIL}">제33회 경주벚꽃마라톤대회 재접수 안내</a>'
    result = refresh()
    assert result["status"] == "review" and [r["course"] for r in result["review"]] == ["5K"]
    pages[GUIDE], pages[LIST] = FUTURE, listing
    assert [c["kind"] for c in refresh()["candidates"]] == ["new"]
    assert refresh()["candidates"] == []
    pages[GUIDE] = FUTURE.replace("31일(수) 10시", "31일(수) 11시")
    [change] = refresh()["candidates"]
    assert change["changes"]["start"] == dict(before="2026-12-31T10:00:00+09:00", after="2026-12-31T11:00:00+09:00")
    assert refresh(True)["candidates"][0]["kind"] == "new"
    schedules = app.view()[0]["schedules"]
    pages[GUIDE] = "대회 요강 등록된 대회가 없습니다"
    assert refresh()["status"] == "empty"
    pages[GUIDE] = "unexpected page"
    assert refresh()["status"] == "failed"
    assert app.view()[0]["schedules"] == schedules
    assert calls[-3:] == [True,False,False]


def test_history_write_failure_rolls_back_schedule(tmp_path, monkeypatch):
    app = Manager(tmp_path / "test.sqlite", adapters={
        (GUIDE, LIST): lambda live: collect(lambda url: FUTURE if url == GUIDE else "공지사항 총 0건")})
    target = app.save("경주", GUIDE, LIST, True)
    record = app.record

    def fail_before_commit(db, i, request, at, mode, result):
        if result["status"] == "ok":
            raise RuntimeError("fixture: interrupted before history insert")
        record(db, i, request, at, mode, result)

    monkeypatch.setattr(app, "record", fail_before_commit)
    app.refresh([target], token())
    [row] = app.view()
    assert row["schedules"] == []
    assert row["history"][0]["status"] == "failed"
    assert row["history"][0]["candidates"] == []


@pytest.mark.parametrize("guide,notice,domain", [
    ("https://other.invalid/guide", LIST, True),
    (GUIDE, "https://other.invalid/notice", True),
    (GUIDE + "?different=1", LIST, False),
])
def test_confirm_new_source(tmp_path, guide, notice, domain):
    from src.race_manager import SourceChange
    adapter = lambda live: collect(lambda url: FUTURE if url == GUIDE else "공지사항 총 0건")
    app = Manager(tmp_path/"test.sqlite", adapters={(GUIDE, LIST): adapter})
    i = app.save("경주", GUIDE, LIST, True)
    app.refresh([i], token())
    before = app.view()
    args = ("경주", guide, notice, False, i)
    with pytest.raises(SourceChange) as prompt:
        app.save(*args)
    change = prompt.value.details
    assert change["domain_changed"] == domain
    with pytest.raises(SourceChange):
        app.save("다른 변경안", guide, notice, False, i, change["token"])
    assert before == app.view()
    with app.writer(), pytest.raises(Busy):
        app.save(*args, change["token"])
    j = app.save(*args, change["token"])
    with pytest.raises(ValueError):
        app.save(*args, change["token"])
    row, = app.view()
    assert row["id"] == j == i and not row["active"]
    assert row["history"] == before[0]["history"] and row["guide"] == guide


def test_only_configured_alias_is_equivalent(tmp_path):
    from src.race_manager import SourceChange
    host = "www.cherrymarathon.co.kr"
    app = Manager(tmp_path/"test.sqlite", aliases={"alias.invalid":host})
    i = app.save("경주", GUIDE, LIST, True)
    app.save("수정", GUIDE.replace(host, host.upper()), LIST.replace(host, "alias.invalid"), False, i)
    [row] = app.view()
    assert row["id"] == i and row["name"] == "수정" and not row["active"] and row["supported"]
    with pytest.raises(SourceChange):
        app.save("수정", GUIDE.replace(host,host[4:]), LIST, False, i)


def test_legacy_registry_keeps_ids_and_history(tmp_path):
    import sqlite3
    path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("""CREATE TABLE targets(id INTEGER PRIMARY KEY, name TEXT UNIQUE NOT NULL COLLATE NOCASE,
                   guide TEXT UNIQUE NOT NULL, notice TEXT NOT NULL, active INTEGER NOT NULL)""")
        db.execute("INSERT INTO targets VALUES(7,'경주',?,?,1)", (GUIDE, LIST))
        db.execute("""CREATE TABLE history(id INTEGER PRIMARY KEY, target INTEGER NOT NULL, token TEXT NOT NULL,
                   at TEXT NOT NULL, mode TEXT NOT NULL, result TEXT NOT NULL, UNIQUE(target,token))""")
        db.execute("""INSERT INTO history VALUES(1,7,'done','2026-12-05','fixture',
                   '{"status":"ok","candidates":[]}')""")
    app = Manager(path)
    [old] = app.view()
    assert old["id"] == 7 and old["history"][0]["at"] == "2026-12-05"
    assert Manager(path).view() == [old]


def test_sport_migration_and_collection_identity(tmp_path):
    from contextlib import closing

    path = tmp_path / "registry.sqlite"
    manager = Manager(path)
    target = manager.save("트레일 러닝 대회", GUIDE, LIST, True)
    manager.refresh([target], token())
    with closing(manager.connect()) as db, db:
        db.execute("ALTER TABLE targets DROP COLUMN sport")
        enrollment = tuple(db.execute("SELECT * FROM enrollment").fetchone())
    manager = Manager(path)
    before = manager.view()[0]
    assert before["sport"] is None
    assert before["history"]
    manager.save(before["name"], GUIDE, LIST, True, target, sport="트레일 러닝")
    assert manager.view()[0] == {**before, "sport": "트레일 러닝"}
    with closing(manager.connect()) as db:
        updated = tuple(db.execute("SELECT * FROM enrollment").fetchone())
        assert updated[1] == enrollment[1] + 1 and updated[2:] == enrollment[2:]
    with pytest.raises(ValueError):
        manager.save(before["name"], GUIDE, LIST, True, target, sport="사이클")
