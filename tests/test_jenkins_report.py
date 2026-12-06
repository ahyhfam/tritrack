import json
import sqlite3

import pytest

from src import tritrack


@pytest.fixture
def job(tmp_path, monkeypatch):
    logs = tmp_path / "telemetry"
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(logs))
    db = tmp_path / "batch.sqlite"
    with sqlite3.connect(db) as connection:
        tritrack.setup(connection, "production", [
            (i, "private-fixture", 1, *pair) for i, pair in enumerate(tritrack.SOURCES.values(), 1)])
    dest = tmp_path / "latest-result.json"
    args = ["--live", "--production-db", str(db), "--report-file", str(dest)]
    return args, dest, db, logs


def test_jenkins_report(job, capsys):
    args, dest, db, logs = job
    timer = "hudson.triggers.TimerTrigger$TimerTriggerCause"
    user = "hudson.model.Cause$UserIdCause"
    for cause in (timer, user):
        tritrack.main(args + ["--jenkins-causes", cause], lambda *_: (None, {}, ""))
        assert len(json.loads(dest.read_text())["targets"]) == 5
        assert dest.stat().st_mode & 0o777 == 0o600
    events = [json.loads(line) for line in (logs/"operations.log").read_text().splitlines()]
    assert [e["trigger"] for e in events if e["event"] == "end"] == ["scheduled", "manual"]
    tritrack.main(args + ["--jenkins-causes", timer+","+user], lambda *_: (None, {}, ""))
    assert json.loads((logs/"operations.log").read_text().splitlines()[-1])["trigger"] == "manual"
    with sqlite3.connect(db) as connection:
        connection.execute("DELETE FROM targets")
    tritrack.main(args)
    assert json.loads(dest.read_text()) == {"targets": [], "previews": [], "deliveries": []}
    assert capsys.readouterr() == ("", "")
    assert "private-fixture" not in (logs/"operations.log").read_text()


@pytest.mark.parametrize("failure", ["collection", "empty", "invalid", "shape"])
def test_preserve_latest_report(job, failure, monkeypatch, capsys):
    args, dest, _, _ = job
    tritrack.main(args, lambda *_: (None, {}, ""))
    before = dest.read_bytes()
    def collect(*_):
        if failure == "collection":
            raise RuntimeError("fixture")
        return None, {}, ""
    if failure != "collection":
        payload = {"empty": "", "invalid": "{", "shape": "{}"}[failure]
        monkeypatch.setattr(json, "dump", lambda obj, stream, **kw: stream.write(payload))
    with pytest.raises((ValueError, RuntimeError)):
        tritrack.main(args, collect)
    assert dest.read_bytes() == before
    assert not list(dest.parent.glob(".latest-result-*.tmp"))
    assert capsys.readouterr() == ("", "")
