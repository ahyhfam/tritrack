import json
import sqlite3
from datetime import datetime
from pathlib import Path

from src.cherry_source import KST, LIST
from src.tritrack import batch, report, setup
from src.tritrack_public import BOARD, CLOSING, FIXTURE, NEWS, PRODUCT, SEOUL, SOURCES, public_snapshot
from tests.test_cherry import BASE, DETAIL, NOTICE


def test_five_fixture_sources_and_ended(tmp_path):
    import subprocess
    import sys
    cmd = [sys.executable, "-m", "src.tritrack", "--db", str(tmp_path / "new.sqlite")]
    for _ in range(2):
        view = json.loads(subprocess.check_output(cmd))
    assert view["previews"] == []
    cherry, festival, goyang, seoul, yang = view["targets"]
    assert len(cherry["observed"]) == 3
    assert set(festival["observed"]) == {"초급1","초급2","중급","상급"}
    assert festival["observed"]["중급"]["evidence"]["registration_text"]["url"] == NEWS
    assert any(r["status"] == "HTTP 403" for r in goyang["sources"])
    assert goyang["observed"]["5K"]["evidence"]["race"]["url"] == PRODUCT
    assert "start" not in goyang["observed"]["5K"]
    assert seoul["observed"]["10K"]["evidence"]["edition"]["url"] == SEOUL
    assert yang["observed"]["하프코스"]["general_close_text"] == "4월 30일"
    assert "close" not in yang["observed"]["하프코스"]


def test_cherry_link_and_conflict():
    name = "경주벚꽃마라톤"
    pages = {SOURCES[name][0]: BASE, LIST: "<h1>공지사항</h1>총 0건"}
    db = sqlite3.connect(":memory:")
    setup(db, "fixture", [(1,name,1,*SOURCES[name])])
    calls = []
    def read(url):
        calls.append(url)
        return pages[url]
    def collect(*_):
        return public_snapshot(name, True, read)
    now = datetime(2025,1,1,tzinfo=KST)
    batch(db, True, collect, now)
    old = db.execute("SELECT details FROM editions").fetchone()
    pages[LIST] += f'<a href="{DETAIL}">제33회 경주벚꽃마라톤대회 재접수 안내</a><a href="https://bad.invalid/">제32회 경주벚꽃마라톤대회 접수 안내</a>'
    pages[DETAIL] = NOTICE
    batch(db, True, collect, now)
    assert calls.count(DETAIL) == 1 and len(calls) == 5
    assert db.execute("SELECT details FROM editions").fetchone() == old
    assert len(report(db)["previews"]) == 1


def test_new_seoul_crosscheck():
    name = "서울하프마라톤"
    guide,notice = SOURCES[name]
    pages = {guide:"서울하프마라톤 대회일시 2030년 4월 26일 오전 7시 30분 Half 10km",
             notice:"2030 서울하프마라톤 안내", SEOUL:"대회명 2030 서울하프마라톤 일 시 2030년 4월 26일 오전 7시 30분"}
    assert public_snapshot(name,True,pages.__getitem__)[0] == 2030
    pages[notice] = "2031 서울하프마라톤 안내"
    assert public_snapshot(name,True,pages.__getitem__)[0] is None


def test_yang_new_scope():
    name = "양평마라톤"
    guide,notice = SOURCES[name]
    url = CLOSING[:-3] + "201"
    title = "제29회 양평이봉주마라톤 접수 안내"
    pages = {guide:"제29회 양평이봉주마라톤 대회일시 2027년 6월 6일 오전 8시 참가부문 하프코스, 4km코스",
             notice:"공지사항", BOARD:f'<a href="{url}">{title}</a>',
             url:title+" 하프코스 접수 시작 2027년 4월 10일 오전 9시"}
    edition, rows, _, _ = public_snapshot(name, True, pages.__getitem__)
    assert edition == 29 and rows["하프코스"]["start"].startswith("2027-04-10")
    assert "start" not in rows["4km코스"]


def test_festival_different_program_and_unrelated_registration():
    pages = json.loads((FIXTURE.parent / "public_sources.json").read_text())
    from src.tritrack_public import FESTIVAL
    name = "쉬엄쉬엄 한강 3종 축제"
    for url in SOURCES[name]:
        pages[url] = "축제 안내"
    pages[FESTIVAL] += " 부대행사 별도 접수 2030년 7월 7일 오전 7시"
    assert all(r["start"].startswith("2026-03-31") for r in public_snapshot(name, True, pages.__getitem__)[1].values())
    pages[FESTIVAL] = pages[FESTIVAL].replace("2026. 6. 5.", "2026. 6. 6.")
    assert public_snapshot(name,True,pages.__getitem__)[:2] == (None, {})


def test_goyang_denied_and_wrong_product():
    from urllib.error import HTTPError
    name = "고양특례시하프마라톤"
    guide = SOURCES[name][0]
    calls = []
    def read(url):
        calls.append(url)
        if url == guide:
            raise HTTPError(url,403,"",{},None)
        if url == SOURCES[name][1]:
            return "공지사항"
        assert url == PRODUCT
        return "다른 대회"
    import pytest
    with pytest.raises(HTTPError) as failure:
        public_snapshot(name, True, read)
    assert calls == [guide, SOURCES[name][1], PRODUCT]
    assert failure.value.source_results[0]["status"] == "HTTP 403"


def test_synthetic_future_event_then_mismatch(tmp_path):
    name = "서울하프마라톤"
    guide, notice = SOURCES[name]
    pages = {guide:"서울하프마라톤 대회일시 2030년 4월 26일 오전 7시 30분 Half 10km",
             notice:"2030 서울하프마라톤 안내", SEOUL:"대회명 2030 서울하프마라톤 일 시 2030년 4월 26일 오전 7시 30분"}
    db = sqlite3.connect(tmp_path / "new")
    setup(db, "fixture", [(1,name,1,guide,notice)])
    def run():
        batch(db, True, lambda n,l: public_snapshot(n,l,pages.__getitem__), datetime(2029,1,1,tzinfo=KST))
    run()
    run()
    old = db.execute("SELECT details FROM editions").fetchone()
    pages[SEOUL] = pages[SEOUL].replace("26일", "27일")
    run()
    assert db.execute("SELECT details FROM editions").fetchone() == old
    assert len(report(db)["previews"]) == 1
