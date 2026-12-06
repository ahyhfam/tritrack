from contextlib import closing
from datetime import datetime, timedelta
import sqlite3

import pytest

from src import race_enrollment as q
from src.cherry_source import KST
from src.race_manager import Manager, SourceChange
from src.race_plans import PLANS, SOURCES, SourcePlan
from src.tritrack import batch, setup


@pytest.fixture
def registry(tmp_path):
    manager = Manager(tmp_path/"web.sqlite")
    production = tmp_path/"batch.sqlite"
    targets = [(manager.save(name,*pair,True),name,1,*pair) for name,pair in SOURCES.items()]
    with closing(sqlite3.connect(production)) as db:
        setup(db,"production",targets)
        with db:
            db.execute("INSERT INTO editions VALUES(1,1,'{}')")
            db.execute("INSERT INTO previews VALUES('{}')")
            db.execute("INSERT INTO deliveries VALUES(1,'success','CEXAMPLE','2026-01-01')")
    name = "합성 대회"
    pair = ("https://fixture.invalid/guide","https://fixture.invalid/notice")
    manager.save(name,*pair,True)
    q.migrate(manager.path,production)
    return manager,production,name,pair


def approve(monkeypatch, name, pair):
    monkeypatch.setitem(q.PAIRS,pair,name)
    monkeypatch.setitem(PLANS,name,SourcePlan(pair,name,"notice",(),0))


def observation(pair):
    proof = {key:{"url":pair[0]} for key in ("edition","course","race")}
    return 7, {"10K":{"race":"2027-04-01T09:00:00+09:00","evidence":proof}}, "", [
        {"url":url,"status":"조회"} for url in pair]


def test_six_schedules_and_history(registry,monkeypatch):
    manager,path,name,pair = registry
    calls = []
    def collect(n,live):
        calls.append(n)
        return None, {}, ""
    with closing(sqlite3.connect(path)) as db:
        def schedule():
            calls.clear()
            batch(db,False,collect,targets=q.eligible(manager.path,db))
            return list(calls)
        assert schedule() == list(SOURCES)
        assert q.verify(manager.path,lambda *_: pytest.fail("unsupported source request")) == 1
        assert manager.view()[-1]["enrollment"]["state"] == q.REVIEW
        assert schedule() == list(SOURCES)
        approve(monkeypatch,name,pair)
        monkeypatch.setattr(q,"RULE","new rule")
        assert q.verify(manager.path,lambda n,_:observation(PLANS[n].primary)) == 6
        assert schedule() == [*SOURCES,name]
        assert q.verify(manager.path,lambda *_: pytest.fail("empty queue request")) == 0
        for _ in range(2):
            q.migrate(manager.path,path)
        assert db.execute("SELECT * FROM deliveries").fetchall() == [(1,"success","CEXAMPLE","2026-01-01")]
        assert db.execute("SELECT * FROM previews").fetchall() == [("{}",)]
        assert db.execute("SELECT * FROM editions").fetchall() == [(1,1,"{}")]
        manager.save(name,*pair,False,6)
        assert schedule() == list(SOURCES)


def test_retry_overlap_recovery_and_stale_result(registry,monkeypatch):
    manager,path,name,pair = registry
    approve(monkeypatch,name,pair)
    now = datetime(2026,12,6,tzinfo=KST)
    calls = []
    def unavailable(*args):
        assert q.verify(manager.path,lambda *_: pytest.fail("overlap")) == 0
        calls.append(1)
        raise TimeoutError()
    for minute in range(82):
        time = now + timedelta(minutes=minute)
        q.verify(manager.path,unavailable,lambda:time)
        assert len(calls) == sum(minute>=i for i in (0,5,20,80))
    assert manager.view()[-1]["enrollment"]["reason"] == "자동 재시도 소진"
    manager.save(name,*pair,False,6)
    manager.save(name,*pair,True,6)
    def interrupted(*args):
        raise KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        q.verify(manager.path,interrupted)
    assert manager.view()[-1]["enrollment"]["state"] == q.RUNNING
    def changed(*args):
        edit = (name,pair[0]+"/changed",pair[1],True,6)
        with pytest.raises(SourceChange) as approval:
            manager.save(*edit)
        manager.save(*edit,confirmation=approval.value.details["token"])
        return observation(pair)
    assert q.verify(manager.path,changed) == 1
    assert manager.view()[-1]["enrollment"]["state"] == q.PENDING
    assert q.verify(manager.path,lambda *_: pytest.fail("unknown URL")) == 1
    with closing(sqlite3.connect(path)) as db:
        assert len(q.eligible(manager.path,db)) == 5


def test_conflict_and_invalid_database(registry,monkeypatch):
    manager,path,name,pair = registry
    approve(monkeypatch,name,pair)
    result = observation(pair)
    result[1]["10K"]["evidence"]["edition"]["url"] = "https://unapproved.invalid/"
    q.verify(manager.path,lambda *_:result)
    assert manager.view()[-1]["enrollment"]["state"] == q.REVIEW
    with closing(sqlite3.connect(path)) as db:
        db.execute("DELETE FROM settings")
        db.commit()
        with pytest.raises(ValueError):
            q.eligible(manager.path,db)


def test_only_new_target_verified_and_changed_active_version_discarded(registry,monkeypatch):
    manager,path,name,pair = registry
    approve(monkeypatch,name,pair)
    called = []
    def observe(n,live):
        called.append(n)
        return observation(pair)
    def toggle(n,live):
        manager.save(name,*pair,False,6)
        manager.save(name,*pair,True,6)
        return observe(n,live)
    assert q.verify(manager.path,toggle) == 1
    with closing(sqlite3.connect(path)) as db:
        assert len(q.eligible(manager.path,db)) == 5
        assert q.verify(manager.path,observe) == 1
        assert called == [name,name]
        snapshot = q.eligible(manager.path,db)
        assert [t[0] for t in snapshot] == list(range(1,7))
        manager.save(name,*pair,False,6)
        visited = []
        def partial(n,live):
            visited.append(n)
            if len(visited) == 1:
                raise OSError()
            return None, {}, ""
        batch(db,False,partial,targets=snapshot)
        assert visited == [*SOURCES,name]
        assert len(q.eligible(manager.path,db)) == 5
        for t in manager.view():
            manager.save(t["name"],t["guide"],t["notice"],False,t["id"])
        assert q.eligible(manager.path,db) == []
        batch(db,False,lambda *_:pytest.fail("empty schedule"),targets=[])
