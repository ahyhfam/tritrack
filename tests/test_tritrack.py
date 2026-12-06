import sqlite3
from datetime import datetime

from src.tritrack import SOURCES, batch, report, setup
from src.cherry_source import KST
from src.tritrack_sources import snapshot


def test_fixtures_and_errors():
    db = sqlite3.connect(":memory:")
    setup(db, "fixture", None)
    batch(db, False, snapshot)
    batch(db, False, snapshot)
    view = report(db)
    assert [r["status"] for r in view["targets"]] == ["성공","실패","확인 필요","확인 필요","확인 필요"]
    assert len(view["previews"]) == 1
    seoul = view["targets"][3]["observed"]
    assert seoul["10K"]["start"] == "2025-12-18T14:00:00+09:00"
    assert view["targets"][4]["observed"]["하프코스"]["race"] == "2026-06-06T08:00:00+09:00"


def test_registration_recovery_and_skips():
    db = sqlite3.connect(":memory:")
    setup(db, "fixture", None)
    db.execute("UPDATE targets SET active=0 WHERE id IN (2,3,4)")
    db.execute("UPDATE targets SET notice=notice||'?x' WHERE id=5")
    now = datetime(2025, 1, 1, tzinfo=KST)
    calls = []

    def ok(name, live):
        calls.append(name)
        return snapshot(name, False)

    def fail(*args):
        raise OSError("secret-value")

    for fn in (ok, ok, fail, fail, ok, fail):
        batch(db, False, fn, now)
    view = report(db)
    assert calls == ["경주벚꽃마라톤"] * 3
    assert [p["title"] for p in view["previews"]] == ["[테스트] 대회 최초 등록", "[테스트] 배치 오류", "[테스트] 배치 오류"]
    assert len(view["targets"][0]["verified"][0]["courses"]) == 3
    assert "secret-value" not in str(view)


def test_import_exact_fields_and_cli(tmp_path, monkeypatch, capsys):
    import json
    import sys
    from src.tritrack import main
    source = tmp_path / "registry"
    db = sqlite3.connect(source)
    db.execute("CREATE TABLE targets(id,name,active,guide,notice)")
    db.execute("CREATE TABLE history(secret)")
    db.execute("INSERT INTO history VALUES('private sentinel')")
    db.execute("INSERT INTO targets VALUES(?,?,?,?,?)", (81, "경주", 1, *SOURCES["경주벚꽃마라톤"]))
    db.commit()
    db.close()
    original = source.read_bytes()
    args = ["tritrack", "--db", str(tmp_path / "preview")]
    for tail in (["--import-targets", str(source)], [], ["--show"]):
        monkeypatch.setattr(sys, "argv", args + tail)
        main()
        data = json.loads(capsys.readouterr().out)
        assert len(data["targets"]) == 1 and data["targets"][0]["id"] == 81
    assert data["targets"][0]["status"] == "성공"
    assert source.read_bytes() == original
    assert b"private sentinel" not in (tmp_path / "preview").read_bytes()


def test_interruption_and_additional_course():
    db = sqlite3.connect(":memory:")
    setup(db, "fixture", [(14, "경주", 1, *SOURCES["경주벚꽃마라톤"])])
    now = datetime(2025, 1, 1, tzinfo=KST)
    edition, rows, _ = snapshot("경주벚꽃마라톤", False)
    for courses in ({"하프": rows["하프"]}, rows):
        batch(db, False, lambda *_: (edition, courses, ""), now)
    db.execute("UPDATE settings SET running=1")
    batch(db, False, lambda *_: (None, {}, ""), now)
    view = report(db)
    assert [p["title"] for p in view["previews"]] == ["[테스트] 대회 최초 등록", "[테스트] 배치 오류"]
    assert len(view["targets"][0]["verified"][0]["courses"]) == 3
