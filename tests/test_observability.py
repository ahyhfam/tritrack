import fcntl
from io import BytesIO
import json
import sqlite3
from types import SimpleNamespace
from urllib.error import HTTPError

import pytest

from src import race_web
from src.observability import source_request
from src.tritrack import SOURCES, main, setup


def test_production_entrypoint_and_duplicate(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path))
    path = tmp_path / "dedicated"
    names = list(SOURCES)
    with sqlite3.connect(path) as db:
        setup(db, "production", [(i,n,i!=4,*SOURCES[n]) for i,n in enumerate(names)])
    def collect(name, live):
        assert live
        if name == names[0]:
            try:
                with source_request("primary"):
                    raise HTTPError("private",403,"private",{},None)
            except HTTPError:
                pass
            with source_request("supplement"):
                return None, {}, ""
        if name == names[1]:
            return None, {}, "private review"
        if name == names[2]:
            with source_request("primary"):
                raise TimeoutError("private timeout")
        return None, {}, ""
    args = ["--live","--production-db",str(path)]
    main(args + ["--trigger","scheduled"], collector=collect)
    assert capsys.readouterr().out == ""
    with open(str(path)+".lock","a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with pytest.raises(BlockingIOError):
            main(args, collector=collect)
    data = (tmp_path/"operations.log").read_text()
    assert "private" not in data and str(path) not in data
    rows = [json.loads(line) for line in data.splitlines()]
    end, = [r for r in rows if r["event"]=="end"]
    assert [end[k] for k in ("targets","success","review","failed","skipped")] == [5,2,1,1,1]
    assert end["outcome"]=="completed" and end["trigger"]=="scheduled"
    assert [r["outcome"] for r in rows if r["event"]=="source"] == ["forbidden","ok","timeout"]
    assert rows[-1]["event"]=="duplicate" and rows[-1]["trigger"]=="manual"
    with sqlite3.connect(path) as db:
        db.execute("DELETE FROM targets")
    main(args, collector=collect)
    last=json.loads((tmp_path/"operations.log").read_text().splitlines()[-1])
    assert last["outcome"]=="completed" and last["targets"]==0


def test_web_handler_counts_only_api_and_buckets(tmp_path, monkeypatch):
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR",str(tmp_path))
    clock=iter([0,.02, 1,1.2, 2,2.6, 3,3.1, 4,4.1])
    monkeypatch.setattr(race_web,"monotonic",lambda:next(clock))
    class Manager:
        def view(self):
            if self.broken:
                raise ValueError("private-error")
            return []
    manager=Manager()
    handler=race_web.handler(manager)
    def get(path,broken=False):
        manager.broken=broken
        h=handler.__new__(handler)
        h.rfile=BytesIO(f"GET {path} HTTP/1.0\r\nHost: localhost:8040\r\n\r\n".encode())
        h.wfile=BytesIO()
        h.server=SimpleNamespace(server_port=8040)
        h.handle_one_request()
        return h.wfile.getvalue()
    assert b"200 OK" in get("/api/targets")
    assert b"404" in get("/api/private?secret")
    assert b"500" in get("/api/targets",True)
    get("/style.css")
    get("/metrics")
    text=(tmp_path/"web.prom").read_text()
    assert "private" not in text and "secret" not in text
    assert len([l for l in text.splitlines() if l.startswith("tritrack_api_seconds_count{")])==3
    for route,status,limit in [("/api/targets",200,"0.025"),("/api/other",404,"0.25"),("/api/targets",500,"1.0")]:
        assert f'le="{limit}",method="GET",route="{route}",status="{status}"}} 1.0' in text

def test_preflight_failure_and_fixture_separation(tmp_path, monkeypatch):
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path))
    main(["--db",str(tmp_path/"preview")])
    logfile = tmp_path/"operations.log"
    assert not logfile.exists()
    missing = tmp_path/"missing"
    with pytest.raises(SystemExit):
        main(["--production-db",str(missing),"--live"])
    first,last = map(json.loads, logfile.read_text().splitlines())
    assert first["run_id"] == last["run_id"]
    assert last["outcome"] == "failed" and last["stage"] == "setup"
    assert not missing.exists()
