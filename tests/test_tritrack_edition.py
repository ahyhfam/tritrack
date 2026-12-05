from datetime import datetime
import json
import sqlite3

import pytest

from src.tritrack import KST, SOURCES, batch, setup
from src.tritrack_sources import snapshot
from src.tritrack_slack import representative
from src.tritrack_preview import page


@pytest.mark.parametrize("name,count", [("서울하프마라톤", 2), ("양평마라톤", 4)])
def test_partial_edition_lifecycle(tmp_path, name, count):
    path = tmp_path / "preview.sqlite"
    db = sqlite3.connect(path)
    setup(db, "fixture", [(7, name, 1, *SOURCES[name])])
    now = datetime(2025, 1, 1, tzinfo=KST)
    edition, rows, reason = snapshot(name, False)
    original = next(iter(rows.values()))["race"][:10]
    assert len(rows) == count and reason and edition

    def run():
        batch(db, False, lambda *_: (edition, rows, reason), now)

    run()
    run()
    rows["합성 종목"] = dict(next(iter(rows.values())), start=None)
    for r in rows.values():
        r["race"] = original + "T23:30:00+09:00"
    run()
    day = "2027-01-01"
    for r in rows.values():
        r["race"] = "2026-12-31T16:00:00+00:00"
    run()
    run()
    for r in rows.values():
        r["race"] = None
    run()
    batch(db, False, lambda *_: (None, rows, reason), now)

    def failed(*_):
        raise TimeoutError()
    batch(db, False, failed, now)
    events = [json.loads(v) for v, in db.execute("SELECT message FROM previews")]
    assert [e["title"] for e in events] == ["[테스트] 대회 최초 등록", "[테스트] 대회일 변경", "[테스트] 배치 오류"]
    assert len(events[0]["종목"]) == count and "확인 필요" in events[0]["접수확인"]
    assert events[1]["변경"] == f"{original} → {day}"
    assert day in page(path).decode()
    db.close()


def test_preexisting_row_first_date_and_ended():
    name = "서울하프마라톤"
    db = sqlite3.connect(":memory:")
    setup(db, "fixture", [(1, name, 1, *SOURCES[name])])
    edition, rows, reason = snapshot(name, False)
    db.execute("INSERT INTO editions VALUES(?,?,?)", (1, edition, '{"하프":{"race":null}}'))
    batch(db, False, now=datetime(2025, 1, 1, tzinfo=KST))
    batch(db, False, lambda *_: (edition+1, rows, reason), datetime(2027, 1, 1, tzinfo=KST))
    assert db.execute("SELECT count(*) FROM previews").fetchone()[0] == 0
    assert representative("date-change")["변경"] == "2026-04-04 → 2026-04-05"


@pytest.mark.parametrize("name,old,new", [
    ("서울하프마라톤", "2026 서울하프마라톤", "2027 서울하프마라톤"),
    ("양평마라톤", "제28회 양평이봉주마라톤", "제29회 양평이봉주마라톤"),
])
def test_mixed_guide_and_notice_batch(name, old, new):
    from src.tritrack_sources import FIXTURE

    guide, _ = json.loads((FIXTURE.parent / "tritrack.json").read_text())[name]
    urls = SOURCES[name]
    pages = {urls[0]: guide, urls[1]: f"<a>{old} 안내</a>"}
    db = sqlite3.connect(":memory:")
    setup(db, "fixture", [(1, name, 1, *urls)])

    def run():
        batch(db, False, lambda adapter, _: snapshot(adapter, True, pages.__getitem__),
              datetime(2025, 1, 1, tzinfo=KST))

    run()
    baseline = db.execute("SELECT * FROM editions").fetchall()
    pages[urls[1]] = f"<a>{new} 일정 변경</a>"
    for ambiguous in (guide, guide.replace(old, ""), guide.replace(old, f"<a>{new}</a>")):
        pages[urls[0]] = ambiguous
        run()
        assert db.execute("SELECT * FROM editions").fetchall() == baseline
        assert db.execute("SELECT status FROM targets").fetchone()[0] == "확인 필요"
        assert db.execute("SELECT count(*) FROM previews").fetchone()[0] == 1
    pages[urls[0]] = guide.replace(old, new).replace("대회일시 2026년", "대회일시 2027년")
    pages[urls[1]] = f"<a>{old} 추가 접수</a><a>{new} 안내</a><a>일정 변경</a>"
    run()
    run()
    events = [json.loads(v) for v, in db.execute("SELECT message FROM previews")]
    assert len(events) == 2 and events[-1]["title"] == "[테스트] 대회 최초 등록"
    assert events[-1]["대회일"].startswith("2027-")
    assert events[-1]["회차"] == (2027 if name == "서울하프마라톤" else 29)
    if name == "서울하프마라톤":
        assert events[-1]["접수확인"] == "확인"
        pages[urls[1]] += f"<a>{new} 추가 접수</a>"
        run()
        assert db.execute("SELECT reason FROM targets").fetchone()[0] == "추가 접수 공지 확인 필요"
    db.close()
