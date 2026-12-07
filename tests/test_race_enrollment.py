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


GUIDE_TEXT = "<p>대회명 제7회 합성 대회 대회일시 2027년 4월 1일 오전 9시 참가부문 10K; 10K 참가비: 30,000원</p>"
NOTICE_TEXT = "<p>제7회 합성 대회 10K 접수 시작: 2027년 1월 1일 오전 9시 10K 접수 마감: 선착순 마감</p>"


def test_first_run_confirmation_retries_and_delivery(registry):
    from src.tritrack_public import public_snapshot
    from src.tritrack_delivery import deliver
    manager,path,name,pair = registry
    pages = dict(zip(pair,(GUIDE_TEXT,NOTICE_TEXT)))
    assert manager.view()[-1]["enrollment"]["state"] == q.READY
    with pytest.raises(ValueError):
        manager.save(name,*pair,True)
    with closing(sqlite3.connect(path)) as db:
        calls = []
        def collect(n, live):
            calls.append(n)
            return public_snapshot(n,False)
        def schedule(reader):
            targets = q.eligible(manager.path,db)
            batch(db,False,collect,targets=targets,reader=reader,channel="CFAKE")
            return targets
        requested = []
        def read(url):
            requested.append(url)
            return pages[url]
        targets = schedule(read)
        assert requested == list(pair) and calls == list(SOURCES)
        def status():
            return db.execute("SELECT status FROM targets WHERE id=6").fetchone()[0]
        def confirmed():
            return db.execute("SELECT details FROM editions WHERE target=6").fetchone()
        assert status() == "성공"
        saved = confirmed()
        assert '30000' in saved[0] and pair[1] in saved[0]
        sent = []
        def transport(channel, msg, token):
            sent.append(msg)
            return "success"
        deliver(db,"CFAKE","fake",transport,schedule=targets)
        assert sum(msg.get("대상")==6 for msg in sent) == 1
        def error(url):
            raise OSError()
        schedule(error)
        assert status() == "실패" and confirmed() == saved
        pages[pair[1]] = NOTICE_TEXT.replace("제7회","제6회")
        schedule(read)
        assert status() == "확인 필요" and confirmed() == saved
        pages[pair[1]] = NOTICE_TEXT
        targets = schedule(read)
        deliver(db,"CFAKE","fake",transport,schedule=targets)
        assert status() == "성공" and sum(msg.get("대상")==6 for msg in sent) == 1
        assert db.execute("SELECT outcome FROM deliveries WHERE event_id=1").fetchone() == ("success",)


@pytest.mark.parametrize("mutation",["edit","deactivate","delete","toggle"])
def test_change_during_collection(registry,mutation):
    manager,path,name,pair = registry
    with closing(sqlite3.connect(path)) as db:
        selected = q.eligible(manager.path,db)
        def change(url):
            if url == pair[0]:
                if mutation == "edit":
                    args = name,pair[0]+"/updated",pair[1],True,6
                    with pytest.raises(SourceChange) as consent:
                        manager.save(*args)
                    manager.save(*args,confirmation=consent.value.details["token"])
                elif mutation == "delete":
                    manager.delete(6)
                else:
                    manager.save(name,*pair,False,6)
                    if mutation == "toggle":
                        manager.save(name,*pair,True,6)
            return GUIDE_TEXT if url == pair[0] else NOTICE_TEXT
        batch(db,False,lambda *_:(None,{},""),targets=selected,reader=change,channel="CFAKE")
        assert db.execute("SELECT at FROM targets WHERE id=6").fetchone() == (None,)
        assert not db.execute("SELECT 1 FROM editions WHERE target=6").fetchone()
        assert db.execute("SELECT COUNT(*) FROM deliveries").fetchone() == (1,)
        new = q.eligible(manager.path,db)
        assert len(new) == (6 if mutation in ("edit","toggle") else 5)
        if mutation == "edit":
            assert new[-1][3] == pair[0]+"/updated"


def test_changed_after_collection_before_send(registry):
    from src.tritrack_delivery import deliver
    manager,path,name,pair = registry
    with closing(sqlite3.connect(path)) as db:
        targets = q.eligible(manager.path,db)
        batch(db,False,lambda *_:(None,{},""),targets=targets,reader=dict(zip(pair,(GUIDE_TEXT,NOTICE_TEXT))).__getitem__,channel="CFAKE")
        manager.delete(6)
        deliver(db,"CFAKE","fake",lambda *_:pytest.fail("stale send"),schedule=targets)
        assert db.execute("SELECT outcome FROM deliveries ORDER BY event_id").fetchall() == [("success",),("archived",)]


@pytest.mark.parametrize("url",["http://127.0.0.1","http://[::1]","http://192.168.1.1","http://localhost","http://169.254.169.254","http://user@public.example","file:///etc/hosts"])
def test_unsafe_registration(tmp_path,url):
    with pytest.raises(ValueError):
        Manager(tmp_path/"web").save("대회",url,url,True)


def test_private_redirect(monkeypatch):
    import socket
    from src import public_http as http
    opened = []
    def resolve(host,port,**kwargs):
        ip = "93.184.216.34" if host == "public.example" else "10.0.0.1"
        return [(socket.AF_INET,socket.SOCK_STREAM,6,"",(ip,port))]
    class Redirect:
        status = 302
        def __init__(self,host,*args,**kwargs):
            opened.append(host)
        def request(self, method, path, *, headers): pass
        def getresponse(self): return self
        def getheader(self,name): return "https://another.example/guide"
        def close(self): pass
    monkeypatch.setattr(socket,"getaddrinfo",resolve)
    monkeypatch.setattr(http,"HTTPSConnection",Redirect)
    with pytest.raises(ValueError):
        http.request("https://public.example/",4)
    assert opened == ["public.example"]


def test_snapshot_without_migration_and_new_registration(tmp_path):
    manager = Manager(tmp_path/"registry")
    pair = ("https://fixture.example/g","https://fixture.example/n")
    first = manager.save("합성 대회",*pair,True)
    with closing(sqlite3.connect(tmp_path/"batch")) as db:
        setup(db,"production",[])
        selected = q.eligible(manager.path,db)
        second = manager.save("다음 대회",pair[0]+"2",pair[1]+"2",True)
        assert [r[0] for r in selected] == [first]
        assert [r[0] for r in q.eligible(manager.path,db)] == [first,second]


def test_same_host_redirect_rechecks_dns(monkeypatch):
    import socket
    from src import public_http as http
    calls = []
    def resolve(host,port,**kwargs):
        calls.append(host)
        ip = "93.184.216.34" if len(calls)==1 else "127.0.0.1"
        return [(socket.AF_INET,socket.SOCK_STREAM,6,"",(ip,port))]
    class Redirect:
        status = 301
        def __init__(self,*args,**kwargs): pass
        def request(self, method, path, *, headers): pass
        def getresponse(self): return self
        def getheader(self,name): return "/next"
        def close(self): pass
    monkeypatch.setattr(socket,"getaddrinfo",resolve)
    monkeypatch.setattr(http,"HTTPConnection",Redirect)
    with pytest.raises(ValueError):
        http.request("http://public.example/page",4)
    assert calls == ["public.example","public.example"]


def test_concurrent_edit_discards_failed_observation(registry):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from src.tritrack_delivery import deliver
    manager,path,name,pair = registry
    started, edited = Event(), Event()
    def run():
        def wait_for_edit(url):
            started.set()
            assert edited.wait(5)
            raise OSError("fixture error")
        with closing(sqlite3.connect(path)) as db:
            selected = q.eligible(manager.path,db)
            batch(db,False,lambda *_:(None,{},""),targets=selected,reader=wait_for_edit,channel="CFAKE")
            deliver(db,"CFAKE","fake",lambda *_:pytest.fail("stale failure"),schedule=selected)
            return db.execute("SELECT COUNT(*) FROM faults WHERE target=6").fetchone()[0]
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(run)
        assert started.wait(5)
        try:
            manager.save(name,*pair,False,6)
        finally:
            edited.set()
        assert future.result(timeout=5) == 0
