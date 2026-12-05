import sqlite3

import pytest

from src.tritrack import setup
from src.tritrack_preview import display, page


def test_preview_reads_only_identified_database(tmp_path):
    path = tmp_path / "fixture.sqlite"
    with pytest.raises(sqlite3.OperationalError):
        page(path)
    assert not path.exists()
    db = sqlite3.connect(path)
    with pytest.raises(ValueError):
        page(path)
    setup(db, "fixture", [(1, "<unknown>", 1, "javascript:alert(1)", "invalid")])
    db.close()
    before = path.read_bytes()
    html = page(path).decode()
    assert "&lt;unknown&gt;" in html and 'href="javascript:' not in html
    assert "미확인" in html and "실제 발송 미실시" in html
    assert path.read_bytes() == before
    assert display("2026-12-05T15:00:00Z") == "2026-12-06 00:00:00"
