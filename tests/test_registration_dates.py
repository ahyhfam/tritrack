from contextlib import closing
from datetime import datetime
from http.server import ThreadingHTTPServer
import json
from shutil import which
import sqlite3
from threading import Thread

import pytest

from src.cherry_source import KST
from src.race_enrollment import eligible
from src.race_manager import Manager
from src.race_web import handler
from src.registration_dates import window
from src.tritrack import batch, setup
from src.tritrack_delivery import deliver
from src.tritrack_public import generic_snapshot

PAIR = ("https://calendar.example/guide", "https://calendar.example/notice")
NAME = "봄대회"
GUIDE = """<h2>2027봄대회 마스터즈</h2><p>일시/장소 2027. 2. 28.(일) 08:00</p>
<table><tr><th>종목</th><th>참가비</th></tr><tr><td>풀코스</td><td>90,000원</td></tr>
<tr><td>10km</td><td>60,000원</td></tr><tr><td>건강달리기</td><td>30,000원</td></tr></table>
<table><tr><th>구분</th><th>기간</th><th>내용</th></tr>
<tr><td rowspan="4">1차접수</td><td>10.12.(월) ~ 10.18.(일)</td><td>풀코스 신청</td></tr>
<tr><td>10.19 ~ 10.25</td><td>풀코스 결제</td></tr>
<tr><td>2026.10.26.(월) ~ 11.01.(일)</td><td>10km 및 건강달리기 신청</td></tr>
<tr><td>11.02 ~ 11.08</td><td>10km 및 건강달리기 환불 신청</td></tr>
<tr><td>추가접수</td><td>2026.12.30 ~ 1.02</td><td>풀코스 신청</td></tr></table>"""
NOTICE = "<p>2027 봄대회 1차접수 풀코스 신청 시작일 2026년 10월 12일</p>"


def parse(guide=GUIDE, notice=NOTICE):
    return generic_snapshot(NAME, PAIR, dict(zip(PAIR, (guide, notice))).__getitem__)


def test_phase_audience_and_precision():
    _, rows, reason, _ = parse()
    assert not reason
    regular, extra = rows["풀코스"]["registration_dates"]
    assert (regular["start"], regular["close"], regular["source"], regular["year_source"]) == (
        "2026-10-12",
        "2026-10-18",
        *PAIR,
    )
    assert (extra["audience"], extra["start"], extra["close"]) == ("추가", "2026-12-30", "2027-01-02")
    for course in ("10km", "건강달리기"):
        (p,) = rows[course]["registration_dates"]
        assert (p["phase"], p["start"], p["close"]) == ("1차접수", "2026-10-26", "2026-11-01")
        assert not rows[course].get("start") and not rows[course].get("close")
    for notice in ("", NOTICE.replace("1차접수", "단체접수"), NOTICE.replace("2027 봄대회", "2026 봄대회")):
        _, rows, reason, _ = parse(notice=notice)
        assert reason == "접수 연도 미확인"
        p = rows["풀코스"]["registration_dates"][0]
        assert (p["start"], p["close"], p["precision"], p["time_precision"]) == (
            "10-12",
            "10-18",
            "month-day",
            "미공개",
        )


@pytest.mark.parametrize(
    "raw", ["2026.10.12.(일) ~ 10.18", "2026.10.12 ~ 10.11", "2027.02.27 ~ 03.01", "2026.02.30 ~ 03.01"]
)
def test_invalid_windows(raw):
    assert window(raw, "1차", "일반", "2027-02-28")["issue"]


def test_same_scope_conflict():
    alternate = GUIDE.replace("<td>추가접수</td>", "<td>1차접수</td>")
    assert "불일치" in parse(alternate)[2]
    assert "불일치" in parse(notice=NOTICE.replace("12일", "13일"))[2]


def test_scheduled_calendar_browser(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    manager = Manager(tmp_path / "web")
    target = manager.save(NAME, *PAIR, True)
    path = tmp_path / "batch"
    pages = dict(zip(PAIR, (GUIDE, NOTICE)))
    with closing(sqlite3.connect(path)) as db:
        setup(db, "production", [])

        def run():
            schedule = eligible(manager.path, db)
            batch(
                db,
                False,
                targets=schedule,
                reader=pages.__getitem__,
                now=datetime(2026, 9, 1, tzinfo=KST),
                channel="CFAKE",
            )
            return schedule

        schedule = run()

        def saved():
            return db.execute("SELECT details FROM editions WHERE target=?", (target,)).fetchone()[0]

        first = saved()
        assert json.loads(first)["풀코스"]["registration_dates"][0]["close"] == "2026-10-18"
        sent = []

        def fake(*args):
            sent.append(args)
            return "success"

        deliver(db, "CFAKE", "fake", fake, schedule=schedule)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(manager, path)) as server:
            thread = Thread(target=server.serve_forever)
            thread.start()
            try:
                with playwright.sync_playwright() as engine:
                    browser = engine.chromium.launch(executable_path=which("chromium"))
                    page = browser.new_page()
                    base = f"http://127.0.0.1:{server.server_port}"
                    api = page.request.get(base + "/api/targets").json()[0]["production"]
                    assert api["status"] == "성공"
                    observed = next(r for r in api["observed"] if r["course"] == "풀코스")
                    assert observed["start"] is None and observed["close"] is None
                    assert observed["registration_dates"][0]["year_source"] == PAIR[1]
                    page.goto(base)
                    page.get_by_role("link", name=NAME, exact=True).click()
                    detail = page.locator("#details")
                    assert "2026-10-12 ~ 2026-10-18 · 시각 미공개" in detail.inner_text()
                    assert detail.get_by_role("link", name="연도 근거").first.get_attribute("href") == PAIR[1]
                    browser.close()
            finally:
                server.shutdown()
                thread.join()
        pages[PAIR[0]] = GUIDE.replace("10.18.(일)", "10.19.(월)")
        schedule = run()
        assert saved() == first
        assert db.execute("SELECT status,reason FROM targets").fetchone() == (
            "확인 필요",
            "접수기간 근거 불일치",
        )
        deliver(db, "CFAKE", "fake", fake, schedule=schedule)
        assert len(sent) == 1


def test_legacy_raw_period_and_timed_record():
    from src.race_batch_view import courses
    from src.race_plans import SourcePlan

    plan = SourcePlan(PAIR, "", "", (), 0)
    legacy = {
        "10km": {
            "registration_periods": ["10.12 ~ 10.18"],
            "start": "2026-10-12T10:00:00+09:00",
            "close": "2026-10-18T16:00:00+09:00",
            "fee": 50000,
            "race": "2027-02-28T08:00:00+09:00",
        }
    }
    (row,) = courses(json.dumps(legacy), plan)
    assert not row["registration_dates"] and row["periods"] == ["10.12 ~ 10.18"]
    assert row["start"] == legacy["10km"]["start"] and row["close"] == legacy["10km"]["close"]


def test_partial_affiliations_and_rowspan_boundary():
    extra_row = "<tr><td>10.15 ~ 10.16</td><td>10km 신청</td></tr>"
    guide = GUIDE.replace("<tr><td>추가접수</td>", extra_row + "<tr><td>단체접수</td>")
    _, rows, reason, _ = parse(guide)
    assert not reason
    assert len(rows["10km"]["registration_dates"]) == 1
    assert rows["풀코스"]["registration_dates"][1]["audience"] == "단체"
