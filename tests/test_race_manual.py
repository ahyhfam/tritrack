import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from http.server import ThreadingHTTPServer
from threading import Event, Thread
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

import pytest

from src.race_manager import Manager
from src.race_plans import SOURCES
from src.race_web import handler
from src.tritrack import setup
from src.tritrack_public import public_snapshot


@pytest.fixture
def site(tmp_path):
    manager = Manager(tmp_path/"web.db")
    batch = tmp_path/"batch.db"
    targets = [(manager.save(n,*p,True),n,1,*p) for n,p in SOURCES.items()]
    (tmp_path/"batch.db.lock").touch()
    with closing(sqlite3.connect(batch)) as db:
        setup(db,"production",targets)
    calls, overrides = [], {}
    def collect(name, live):
        assert live is True
        calls.append(name)
        if name in overrides:
            return overrides[name]()
        return public_snapshot(name,False)
    with ThreadingHTTPServer(("127.0.0.1",0), handler(manager,batch,collect,dispatch=lambda *_: None)) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            yield url, manager, batch, calls, overrides
        finally:
            server.shutdown()
            thread.join()


def request(site, route, **data):
    url = site[0]+"/api/"+route
    with urlopen(Request(url, data=json.dumps(data).encode() if data else None,
                         headers={"Content-Type":"application/json"})) as response:
        parsed = json.load(response)
        return parsed["result"] if data else parsed


def test_partial_retry_and_save(site):
    url, manager, batch, calls, overrides = site
    names = list(SOURCES)
    def fail():
        raise OSError()
    overrides[names[1]] = fail
    token = str(uuid4())
    targets = request(site,"targets")
    assert len(targets)==5 and all(t["supported"] for t in targets)
    before = [p.read_bytes() for p in (manager.path,batch)]
    args = dict(ids=[1,1,2],token=token)
    rows = request(site,"refresh",**args)
    assert rows[0]["changes"] and rows[1]["status"]=="실패"
    assert request(site,"refresh",**args)==rows and calls==names[:2]
    assert before==[p.read_bytes() for p in (manager.path,batch)]
    assert request(site,"confirm",token=token)==1
    assert request(site,"confirm",token=token)==0
    assert batch.read_bytes()==before[1]
    assert len(Manager(manager.path).view()[0]["history"])==1
    overrides.clear()
    rows=request(site,"refresh",ids=[1,2],token=str(uuid4()))
    assert not rows[0]["changes"] and rows[1]["changes"]
    assert calls==names[:2]*2


@pytest.mark.parametrize("change",["guide","notice","edition","value"])
def test_changed_baseline(site,change):
    _, manager, batch, _, _ = site
    token=str(uuid4())
    with closing(sqlite3.connect(batch)) as db, db:
        db.execute("INSERT INTO editions VALUES(1,1,'{}')")
    assert request(site,"refresh",ids=[1],token=token)[0]["changes"]
    if change in ("guide","notice"):
        with closing(manager.connect()) as db, db:
            db.execute(f"UPDATE targets SET {change}='https://example.invalid/' WHERE id=1")
    else:
        with closing(sqlite3.connect(batch)) as db, db:
            if change=="edition":
                db.execute("UPDATE editions SET edition=2")
            else:
                db.execute("""UPDATE editions SET details='{"5K":{"fee":10}}'""")
    with pytest.raises(HTTPError):
        request(site,"confirm",token=token)
    assert not manager.view()[0]["history"]


def test_cancel_during_collection_and_invalid_selection(site):
    _, manager, batch, calls, overrides=site
    manager.save("비활성",*list(SOURCES.values())[3],False,4)
    unsupported=manager.save("미지원","https://example.invalid/g","https://example.invalid/n",True)
    assert next(t for t in request(site,"targets") if t["id"]==unsupported)["supported"]
    for ids in ([],[4]):
        with pytest.raises(HTTPError):
            request(site,"refresh",ids=ids,token=str(uuid4()))
    assert not calls
    entered, release=Event(),Event()
    name=next(iter(SOURCES))
    def blocked():
        entered.set()
        assert release.wait(5)
        return public_snapshot(name,False)
    overrides[name]=blocked
    token=str(uuid4())
    before=[p.read_bytes() for p in (manager.path,batch)]
    with ThreadPoolExecutor() as pool:
        job=pool.submit(request,site,"refresh",ids=[1,2],token=token)
        assert entered.wait(5)
        with pytest.raises(HTTPError):
            request(site,"refresh",ids=[1,2],token=token)
        request(site,"cancel",token=token)
        release.set()
        assert job.result()==[]
    assert calls==[name]
    with pytest.raises(HTTPError):
        request(site,"confirm",token=token)
    assert before==[p.read_bytes() for p in (manager.path,batch)]


def test_conflict_and_missing_preserve_confirmed(site):
    name=next(iter(SOURCES))
    token=str(uuid4())
    initial=request(site,"refresh",ids=[1],token=token)[0]
    request(site,"confirm",token=token)
    def partial():
        edition,rows,_,checks=public_snapshot(name,False)
        for row in rows.values():
            row.update(fee=999, start=None,field_status={"fee":"근거 불일치","start":"미공개"})
        return edition,rows,"종목별 보완 근거 불일치",checks
    site[4][name]=partial
    token=str(uuid4())
    result=request(site,"refresh",ids=[1],token=token)[0]
    assert result["status"]=="종목별 보완 근거 불일치" and not result["changes"]
    assert request(site,"confirm",token=token)==0
    assert site[1].view()[0]["history"][0]["values"]==initial["values"]


def test_mixed_fields_and_no_client_source(site):
    name=next(iter(SOURCES))
    with pytest.raises(HTTPError):
        request(site,"refresh",ids=[1],token=str(uuid4()),url="https://example.invalid/")
    assert site[3]==[]
    token=str(uuid4())
    first=request(site,"refresh",ids=[1],token=token)[0]
    request(site,"confirm",token=token)
    course=next(iter(first["values"]))
    old=first["values"][course]
    def partial():
        edition,rows,_,checks=public_snapshot(name,False)
        rows[course].update(start=None,fee=old["fee"]+1000)
        return edition,rows,"종목별 필수 정보 확인 필요",checks
    site[4][name]=partial
    token=str(uuid4())
    result=request(site,"refresh",ids=[1],token=token)[0]
    assert [(c["field"],c["before"],c["after"]) for c in result["changes"]]==[("fee",old["fee"],old["fee"]+1000)]
    request(site,"confirm",token=token)
    stored=Manager(site[1].path).view()[0]["history"][0]["values"][course]
    assert stored==dict(old,fee=old["fee"]+1000)


@pytest.mark.parametrize("when,expected", [
    ("2025-02-01T00:00:00.000002+00:00", 50000),
    ("2025-02-01T00:00:00+00:00", 40000),
    ("2025-02-01T09:00:00.000001+09:00", "conflict"),
    ("2025-02-01T09:00:00", "conflict"),
    (None, "conflict"),
])
def test_same_edition_field_confirmation(site, when, expected):
    _, manager, path, _, overrides = site
    name = next(iter(SOURCES))
    edition, rows, reason, checks = public_snapshot(name, False)
    course = "하프"
    proof = rows[course]["evidence"]["fee"]
    manual_at = "2025-02-01T09:00:00.000001+09:00"
    change = dict(course=course, field="fee", before=None, after=40000, source=proof["url"], at=manual_at)
    old = dict(edition=edition, changes=[change], values={course: {"fee": 40000}})
    with closing(manager.connect()) as db, db:
        manager.record(db, 1, "legacy", manual_at, "manual", old)
    proof["at"] = when
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("INSERT INTO editions VALUES(1,?,?)", (edition,json.dumps(rows)))
        db.execute("UPDATE targets SET status='실패',at='2099-01-01T00:00:00+09:00'")
    rows[course]["fee"] = 40000
    overrides[name] = lambda: (edition,rows,reason,checks)
    token = str(uuid4())
    result = request(site,"refresh",ids=[1],token=token)[0]
    resolved = request(site,"targets")[0]["confirmed"]["rows"][course]
    assert resolved["race"]["origin"] == "운영 배치"
    if expected == "conflict":
        assert resolved["fee"]["conflict"] and "충돌" in result["status"]
        assert request(site,"confirm",token=token) == 0
    elif expected == 40000:
        assert resolved["fee"]["origin"] == "수동 확인"
        assert not result["changes"]
    else:
        assert [(c["before"],c["after"]) for c in result["changes"]] == [(50000,40000)]
        assert request(site,"confirm",token=token) == 1
        target = request(site,"targets")[0]
        fee = target["confirmed"]["rows"][course]["fee"]
        assert fee["origin"] == "수동 확인" and fee["at"] == target["history"][0]["confirmed_at"]
        assert target["confirmed"]["rows"][course]["start"]["origin"] == "운영 배치"
    overrides[name] = lambda: (edition+1,rows,reason,checks)
    newer = request(site,"refresh",ids=[1],token=str(uuid4()))[0]
    assert newer["changes"] and all(c["before"] is None for c in newer["changes"])
    overrides[name] = lambda: (edition-1,rows,reason,checks)
    assert request(site,"refresh",ids=[1],token=str(uuid4()))[0]["status"] == "회차 불일치"


def test_new_target_and_save_lock(site, monkeypatch):
    import fcntl

    _, manager, path, _, overrides = site
    name, pair = next(iter(SOURCES.items()))
    # Model a newly registered approved target absent from the batch import.
    with closing(manager.connect()) as db, db:
        db.execute("DELETE FROM targets WHERE id=1")
    target = request(site,"targets",name=name,guide=pair[0],notice=pair[1],active=True)
    assert target > 5 and request(site,"targets")[-1]["supported"]
    lock_path = str(path)+".lock"
    def collect():
        with open(lock_path,"rb") as writer:
            fcntl.flock(writer,fcntl.LOCK_EX | fcntl.LOCK_NB)
            return public_snapshot(name,False)
    overrides[name] = collect
    token = str(uuid4())
    before = [p.read_bytes() for p in (manager.path,path)]
    result = request(site,"refresh",ids=[target],token=token)[0]
    assert result["changes"] and all(c["before"] is None for c in result["changes"])
    with open(lock_path,"rb") as writer:
        fcntl.flock(writer,fcntl.LOCK_EX)
        with pytest.raises(HTTPError) as error:
            request(site,"confirm",token=token)
        assert "다시 조회" in json.load(error.value)["error"]
    assert before == [p.read_bytes() for p in (manager.path,path)]
    original_record = manager.record
    def record(*args):
        with open(lock_path,"rb") as competing_writer:
            with pytest.raises(BlockingIOError):
                fcntl.flock(competing_writer,fcntl.LOCK_EX | fcntl.LOCK_NB)
        original_record(*args)
    monkeypatch.setattr(manager, "record", record)
    with ThreadPoolExecutor() as pool:
        saves = list(pool.map(lambda _: request(site,"confirm",token=token), range(2)))
    assert sorted(saves) == [0,1] and len(manager.view()[-1]["history"]) == 1
    assert path.read_bytes() == before[1]


@pytest.mark.parametrize("problem", ["running","lock"])
def test_save_requires_verifiable_batch(site, problem):
    from pathlib import Path

    token = str(uuid4())
    assert request(site,"refresh",ids=[1],token=token)[0]["changes"]
    if problem == "lock":
        Path(str(site[2])+".lock").unlink()
    else:
        with closing(sqlite3.connect(site[2])) as db, db:
            db.execute("UPDATE settings SET running=1")
    with pytest.raises(HTTPError):
        request(site,"confirm",token=token)
    assert not site[1].view()[0]["history"]
