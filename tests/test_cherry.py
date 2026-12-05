import json
from datetime import datetime
from pathlib import Path
import sqlite3
from urllib.error import HTTPError

import pytest

from src.cherry import FIXTURE, fixture_reader, run
from src.cherry_source import GUIDE, KST, LIST, detail_number

NOW = datetime(2026, 12, 5, tzinfo=KST)
DETAIL = LIST + "?abmode=view&code=B5&no=12388"
NOTICE = (Path(__file__).parent / "fixtures/cherry/notice-12388.html").read_text()
BASE = (FIXTURE / "guide.html").read_text()
FUTURE = BASE.replace("제33회", "제34회").replace("2026년", "2027년").replace("2025년", "2026년")


def collect_fixture(db, guide, listing=None, notice=None):
    pages = {GUIDE: guide, LIST: listing or "<h1>공지사항</h1>총 0건", DETAIL: notice}
    return run(db, pages.__getitem__, NOW)


def snapshot(db):
    with sqlite3.connect(db) as conn:
        return conn.execute("select * from races order by course").fetchall()


def test_closed_edition_and_conflicting_notice(tmp_path):
    db = tmp_path / "test.sqlite"
    assert run(db, fixture_reader(FIXTURE), NOW)["candidates"] == []
    before = snapshot(db)
    for source, edition, course, payload, url, collected in before:
        row = json.loads(payload)
        assert edition == 33 and url == GUIDE and collected == NOW.isoformat()
        assert row["close"] == "2026-02-13T17:00:00+09:00"
        assert row["fee"] == (30000 if course == "5K" else 50000)
        assert row["start"] == f"2025-12-{ {'하프':29,'10K':30,'5K':31}[course]}T10:00:00+09:00"
    assert len(before) == 3
    listing = f'<h1>공지사항</h1>총 0건<a href="{DETAIL}">제33회 경주벚꽃마라톤대회 재접수 안내</a>'
    result = collect_fixture(db, BASE, listing, NOTICE)
    assert result["status"] == "review"
    assert [(r["course"], r["source"]) for r in result["review"]] == [("5K", DETAIL)]
    assert snapshot(db) == before


def test_future_and_changes(tmp_path):
    db = tmp_path / "test.sqlite"
    [new] = collect_fixture(db, FUTURE)["candidates"]
    assert new["kind"] == "new" and set(new["after"]) == {"하프","10K","5K"}
    assert not collect_fixture(db, FUTURE)["candidates"]
    changed = FUTURE.replace("31일(수) 10시", "31일(수) 11시")
    [event] = collect_fixture(db, changed)["candidates"]
    assert event == dict(kind="changed", edition=34, course="5K", source=GUIDE,
                         changes={"start":{"before":"2026-12-31T10:00:00+09:00","after":"2026-12-31T11:00:00+09:00"}})
    assert not collect_fixture(db, changed)["candidates"]


@pytest.mark.parametrize("bad,status", [
    ("<h1>대회 요강</h1>등록된 대회가 없습니다", "empty"), ("<html>error</html>", "failed"),
    (FUTURE.replace("보덕동 행정복지센터 옆 헬기장",""), "review"),
    (FUTURE.replace("2026년 12월 31일", "2027년 12월 31일"), "review"),
    (FUTURE.replace("2026년 12월 31일", "2026년 13월 31일"), "review"),
])
def test_existing_data_preserved(tmp_path, bad, status):
    db = tmp_path / "test.sqlite"
    collect_fixture(db, FUTURE)
    initial = snapshot(db)
    assert collect_fixture(db, bad)["status"] == status
    assert snapshot(db) == initial


@pytest.mark.parametrize("exc", [TimeoutError(), HTTPError(LIST, 503, "Unavailable", {}, None)])
def test_collection_failure_is_atomic(tmp_path, exc):
    db = tmp_path / "test.sqlite"
    collect_fixture(db, FUTURE)
    initial = snapshot(db)
    def load(url):
        if url == GUIDE:
            return FUTURE.replace("50,000","55,000")
        raise exc
    assert run(db, load, NOW)["status"] == "failed"
    assert snapshot(db) == initial


def test_link_scope(tmp_path):
    for url in [DETAIL.replace("www.","external."), DETAIL.replace("community","login"), DETAIL+"&next=outside"]:
        assert not detail_number(url)
    seen = []
    def load(url):
        seen.append(url)
        return BASE if url == GUIDE else f'<h1>공지사항</h1>총 1건<a href="{DETAIL}">제32회 경주벚꽃마라톤대회 재접수 안내</a>'
    assert run(tmp_path/"db", load, NOW)["status"] == "ok"
    assert seen == [GUIDE, LIST]


def test_structure_errors_preserve_previous_snapshot(tmp_path):
    db = tmp_path / "db"
    collect_fixture(db, BASE)
    before = snapshot(db)
    assert collect_fixture(db, BASE, "공지사항 총 6건")["status"] == "failed"
    listing = f'<h1>공지사항</h1><a href="{DETAIL}">제33회 경주벚꽃마라톤대회 재접수 안내</a>'
    assert collect_fixture(db, BASE, listing, "<p>게시글이 없습니다</p>")["status"] == "failed"
    assert snapshot(db) == before


def notice_result(db, guide, body):
    title = "제34회 경주벚꽃마라톤대회 재접수 안내"
    listing = f'<h1>공지사항</h1><a href="{DETAIL}">{title}</a>'
    return collect_fixture(db, guide, listing, f"<h3>{title}</h3>{body}")


@pytest.mark.parametrize("price", ["40,000원", "추후 확정"])
def test_fee_checked_even_with_matching_start(tmp_path, price):
    db = tmp_path / "test.sqlite"
    collect_fixture(db, FUTURE)
    before = snapshot(db)
    body = f"<p>5K 접수 일정 2026년 12월 31일 10시</p><p>5K 참가비 {price}</p>"
    result = notice_result(db, FUTURE.replace("30,000", "35,000"), body)
    assert result["status"] == "review"
    assert [entry["course"] for entry in result["review"]] == ["5K"]
    assert result["candidates"] == [] and snapshot(db) == before
    assert json.loads(next(r[3] for r in before if r[2] == "5K"))["fee"] == 30000


def test_course_deadline_preserves_independent_change(tmp_path):
    db = tmp_path / "test.sqlite"
    collect_fixture(db, FUTURE)
    before = dict((r[2], r) for r in snapshot(db))
    guide = FUTURE.replace("30일(화) 10시", "30일(화) 11시")
    result = notice_result(db, guide, "5K 접수 마감 2027년 2월 12일 17시")
    assert [entry["course"] for entry in result["review"]] == ["5K"]
    [change] = result["candidates"]
    assert change["course"] == "10K" and change["changes"] == {
        "start": {"before": "2026-12-30T10:00:00+09:00", "after": "2026-12-30T11:00:00+09:00"}}
    after = dict((r[2], r) for r in snapshot(db))
    assert after["5K"] == before["5K"] and after["하프"] == before["하프"]
    assert json.loads(after["10K"][3])["start"] == change["changes"]["start"]["after"]


def test_common_and_unspecified_deadlines(tmp_path):
    db = tmp_path / "test.sqlite"
    collect_fixture(db, FUTURE)
    before = snapshot(db)
    deadline = "접수 마감 2027년 2월 12일 17시"
    result = notice_result(db, FUTURE, "공통 " + deadline)
    assert {r["course"] for r in result["review"]} == {"하프", "10K", "5K"}
    assert notice_result(db, FUTURE, deadline)["status"] == "failed"
    assert snapshot(db) == before
