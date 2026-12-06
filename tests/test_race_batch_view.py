import json
import sqlite3

import pytest

from src.race_batch_view import snapshot
from src.race_manager import Manager
from src.race_plans import SOURCES
from src.tritrack import batch, setup


@pytest.fixture
def stores(tmp_path):
    manager = Manager(tmp_path / "web.db")
    path = tmp_path / "batch?#.db"
    items = []
    for name, pair in SOURCES.items():
        key = manager.save(name, *pair, True)
        items.append((key, name, 1, *pair))
    db = sqlite3.connect(path)
    setup(db, "production", items)
    batch(db, False)
    yield manager, path, db
    db.close()


def test_projection_preserves_stores_and_reads_all_five(stores):
    manager, path, db = stores
    before = list(db.iterdump())
    targets = manager.view()
    result = snapshot(path, targets)
    assert len(result) == 5
    for target in targets:
        row = result[target["id"]]
        assert row["observed"] and row["at"].endswith("+09:00")
        assert row["status"] in ("성공", "확인 필요")
        assert any(c["sources"] for c in row["observed"])
    assert list(db.iterdump()) == before
    assert manager.view() == targets


def test_matching_failure_and_committed_refresh(stores):
    manager, path, db = stores
    targets = manager.view()
    original = snapshot(path, targets)
    first = targets[0]["id"]
    assert original[first]["confirmed"]
    db.execute("UPDATE targets SET status='실패',reason='private-secret'")
    assert snapshot(path, targets) == original
    db.commit()
    row = snapshot(path, targets)[first]
    assert row["status"] == "실패" and row["observed"] == []
    assert row["confirmed"] == original[first]["confirmed"]
    assert "private-secret" not in json.dumps(row)
    for field in ("guide", "notice"):
        assert snapshot(path, [dict(targets[0], **{field:"https://example.org/"})])[first]["status"] == "등록 정보 변경"
    assert snapshot(path, [dict(targets[0], active=False)])[first]["status"] == snapshot(path, [targets[0]])[first]["status"]
    assert snapshot(path, [dict(targets[0], id=999)])[999]["status"] == "미수집"


def test_unavailable_registration_survives(stores, tmp_path):
    manager, path, db = stores
    targets = manager.view()
    wrong = tmp_path / "wrong"
    wrong.write_bytes(b"not sqlite")
    missing = tmp_path / "missing"
    db.execute("BEGIN EXCLUSIVE")
    for candidate in (None, wrong, missing, manager.path, path):
        assert {r["status"] for r in snapshot(candidate, targets).values()} == {"조회 불가"}
    assert not missing.exists()
    assert manager.save("새 대회", "https://example.org/a", "https://example.org/b", True)
    db.rollback()
