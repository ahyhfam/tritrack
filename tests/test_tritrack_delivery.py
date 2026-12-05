import json
import sqlite3

import pytest

from src.tritrack import SOURCES, main, setup


def test_manual_live_batch(tmp_path, monkeypatch, capsys):
    registry = tmp_path / "registry"
    db = sqlite3.connect(registry)
    setup(db, "fixture", None)
    db.execute("UPDATE targets SET active=0 WHERE id>2")
    db.execute("INSERT INTO previews VALUES('{}')")
    db.commit()
    db.close()
    path = tmp_path / "dedicated"
    args = ["--live", "--production-db", str(path)]
    main(args + ["--import-targets", str(registry)])
    assert json.loads(capsys.readouterr().out)["previews"] == []

    calls = []
    day = "2099-03-01"
    def collect(name, live):
        assert live
        if name != next(iter(SOURCES)):
            raise TimeoutError()
        return 88, {"하프": {"race": day+"T08:00:00+09:00"}}, "접수 확인 필요"

    send_args = args + ["--send-slack", "CDEST"]
    def fake(channel, event, token):
        assert channel == "CDEST" and token == "synthetic"
        with pytest.raises(BlockingIOError):
            main(send_args, collect, fake)
        calls.append(event["title"])
        if len(calls) == 3:
            raise TimeoutError("sensitive response")
        return "success" if len(calls) == 1 else "failed"

    main(args, collect, fake)
    assert not calls and [r["outcome"] for r in json.loads(capsys.readouterr().out)["deliveries"]] == []
    for approved, test, token in [(None,None,None),("COTHER","CTEST","x"),("CDEST","CDEST","x"),
                                  ("CDEST",None,"x"),("CDEST","CTEST",None)]:
        for key, value in zip(("TRITRACK_APPROVED_PRODUCTION_CHANNEL","TRITRACK_APPROVED_TEST_CHANNEL",
                               "TRITRACK_SLACK_BOT_TOKEN"), (approved,test,token)):
            if value is None:
                monkeypatch.delenv(key, raising=False)
            else:
                monkeypatch.setenv(key,value)
        with pytest.raises(SystemExit):
            main(send_args, collect, fake)
    monkeypatch.setenv("TRITRACK_SLACK_BOT_TOKEN", "synthetic")
    for invalid in (["--db",str(registry)], ["--live","--production-db",str(registry)],
                    ["--production-db",str(path)]):
        with pytest.raises(SystemExit):
            main(invalid + ["--send-slack","CDEST"], collect, fake)
    assert not calls
    main(send_args, collect, fake)
    assert not calls
    # A new edition and a recovered, recurring collection error originate in approved batches.
    main(send_args, lambda name, live: (None, {}, ""), fake)
    original_collect = collect
    def collect(name, live):
        edition, rows, reason = original_collect(name, live)
        return edition + 1, rows, reason
    main(send_args, collect, fake)
    day = "2099-03-02"
    main(send_args, collect, fake)
    main(send_args, collect, fake)
    assert calls == ["[테스트] 대회 최초 등록","[테스트] 배치 오류","[테스트] 대회일 변경"]
    capsys.readouterr()
    main(args + ["--show"])
    result = capsys.readouterr().out
    assert "synthetic" not in result and "sensitive response" not in result
    data = json.loads(result)
    assert [d["outcome"] for d in data["deliveries"]] == ["success","failed","unknown"]
    assert len(data["previews"]) == 5 and day in str(data["targets"][0]["verified"])


def test_claim_survives_process_exit_and_queue_is_atomic(tmp_path):
    from src.tritrack import preview
    from src.tritrack_delivery import deliver
    path = tmp_path / "dedicated"
    db = sqlite3.connect(path)
    setup(db, "production", [])
    with pytest.raises(RuntimeError), db:
        db.execute("INSERT INTO editions VALUES(1,1,'{}')")
        preview(db, "discarded")
        raise RuntimeError()
    for table in ("editions", "previews", "deliveries"):
        assert db.execute(f"SELECT count(*) FROM {table}").fetchone() == (0,)
    with db:
        preview(db, "one", "CDEST")
        preview(db, "two", "CDEST")

    def interrupted(*args):
        raise KeyboardInterrupt()
    with pytest.raises(KeyboardInterrupt):
        deliver(db, "CDEST", "synthetic", interrupted)
    db.close()
    db = sqlite3.connect(path)
    calls = []
    def resume(channel, event, token):
        calls.append(event["title"])
        return "success"
    deliver(db, "CDEST", "synthetic", resume)
    assert calls == ["two"]
    assert db.execute("SELECT outcome FROM deliveries ORDER BY event_id").fetchall() == [("unknown",),("success",)]
    db.close()


def test_legacy_pending_and_interrupted_approved_batch(tmp_path, monkeypatch):
    import src.tritrack as cli
    from src.tritrack import preview
    path = tmp_path / "mixed"
    db = sqlite3.connect(path)
    setup(db, "production", [(1, "경주", 1, *SOURCES["경주벚꽃마라톤"])])
    with db:
        db.execute("""CREATE TRIGGER enqueue_delivery AFTER INSERT ON previews BEGIN
            INSERT INTO deliveries(event_id) VALUES(NEW.rowid); END""")
        preview(db, "legacy")
    db.close()
    monkeypatch.setenv("TRITRACK_APPROVED_PRODUCTION_CHANNEL", "CDEST")
    monkeypatch.setenv("TRITRACK_APPROVED_TEST_CHANNEL", "CTEST")
    monkeypatch.setenv("TRITRACK_SLACK_BOT_TOKEN", "synthetic")
    args = ["--live", "--production-db", str(path)]
    calls = []
    def collect(*args):
        return 1, {"하프": {"race": "2099-12-01T12:00:00+09:00"}}, ""
    def fake(channel, event, token):
        calls.append((channel, event["title"]))
        return "success"
    def interrupt(*args):
        raise KeyboardInterrupt()
    with monkeypatch.context() as scoped:
        scoped.setattr(cli, "deliver", interrupt)
        with pytest.raises(KeyboardInterrupt):
            main(args + ["--send-slack", "CDEST"], collect, fake)
    main(args, collect, fake)
    monkeypatch.setenv("TRITRACK_APPROVED_PRODUCTION_CHANNEL", "COTHER")
    main(args + ["--send-slack", "COTHER"], collect, fake)
    assert calls == []
    with sqlite3.connect(path) as check:
        assert check.execute("SELECT outcome,channel FROM deliveries ORDER BY event_id").fetchall() == [
            ("archived", None), ("pending", "CDEST")]
    monkeypatch.setenv("TRITRACK_APPROVED_PRODUCTION_CHANNEL", "CDEST")
    for _ in range(2):
        main(args + ["--send-slack", "CDEST"], collect, fake)
    assert calls == [("CDEST", "[테스트] 대회 최초 등록")]
