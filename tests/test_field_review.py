from contextlib import closing
from http.server import ThreadingHTTPServer
from shutil import which
import sqlite3
from threading import Thread
from urllib.error import HTTPError

import pytest

from src import race_enrollment
from src.cherry_source import LIST
from src.race_manager import Manager
from src.race_review import decide
from src.race_web import handler
from src.tritrack import batch, setup
from src.tritrack_public import SOURCES, generic_snapshot
from tests.test_cherry import BASE, DETAIL, NOTICE


@pytest.fixture
def race(tmp_path):
    manager = Manager(tmp_path / "registry.sqlite")
    path = tmp_path / "batch.sqlite"
    (tmp_path / "batch.sqlite.lock").touch()
    name = "경주벚꽃마라톤"
    guide, notice = SOURCES[name]
    target = manager.save(name, guide, notice, True)
    listing = f'<h1>공지사항</h1><a href="{DETAIL}">제33회 경주벚꽃마라톤대회 재접수 안내</a>'
    pages = {guide: BASE, LIST: listing, DETAIL: NOTICE}
    with closing(sqlite3.connect(path)) as db:
        setup(db, "production", [(target, name, 1, guide, notice)])
        race_enrollment.migrate(manager.path, path)

        def run():
            def read(url):
                if isinstance(pages[url], Exception):
                    raise pages[url]
                return pages[url]

            batch(db, True, targets=race_enrollment.eligible(manager.path, db), reader=read, channel="CFAKE")
            assert db.execute("SELECT COUNT(*) FROM deliveries WHERE outcome='success'").fetchone() == (0,)
            from src.race_batch_view import snapshot

            return snapshot(path, manager.view())[target]

        yield run, manager, path, pages


def review(result):
    return next(i for row in result["observed"] for i in row["reviews"])


def test_browser_schedule_review(race):
    playwright = pytest.importorskip("playwright.sync_api")
    run, manager, path, pages = race
    result = run()
    assert result["reason"] == "5K 접수 시작일 값 불일치"
    assert [row["course"] for row in result["observed"] if row["reviews"]] == ["5K"]
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(manager, path)) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            with playwright.sync_playwright() as automation:
                browser = automation.chromium.launch(executable_path=which("chromium"))
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}/")
                page.get_by_text(result["reason"], exact=False).first.wait_for()
                page.get_by_role("link", name="경주벚꽃마라톤", exact=True).click()
                form = page.locator("#details article form")
                assert "2025-12-31" in form.inner_text() and "2026-12-31" in form.inner_text()
                assert {a.get_attribute("href") for a in form.locator("a").all()} == {
                    SOURCES["경주벚꽃마라톤"][0],
                    DETAIL,
                }
                form.locator("select").first.select_option(label="주최 측 오기입")
                form.locator("select").last.select_option("0")
                form.locator("input").fill("공식 요강의 접수 시작과 대회일 순서를 확인함")
                form.get_by_role("button").click()
                form.get_by_text("정상 · 수동 확인", exact=False).wait_for()
                browser.close()
        finally:
            server.shutdown()
            thread.join()
    pages[DETAIL] = NOTICE.replace("오전 10시", "10:00")
    assert run()["status"] == "성공"
    pages[DETAIL] = NOTICE.replace("31일", "30일")
    assert review(run())["status"] == "다시 확인 필요"


@pytest.mark.parametrize(
    ("action", "status"), [("판단 보류", "확인 필요"), ("배치 오류", "수집 로직 확인 필요")]
)
def test_decisions_stale_failure(race, action, status):
    run, manager, path, pages = race
    item = review(run())
    data = dict(target=1, key=item["key"], action=action, reason="검토 기록", choice=None)
    with pytest.raises(ValueError):
        decide(manager, path, dict(data, action="주최 측 오기입", choice=1))
    decide(manager, path, data)
    with pytest.raises(ValueError):
        decide(manager, path, data)
    assert review(run())["status"] == status
    pages[DETAIL] = NOTICE.replace("2026년", "2025년")
    assert review(run())["kind"] == "다시 확인 필요"
    with pytest.raises(ValueError):
        decide(manager, path, data)
    pages[DETAIL] = HTTPError(DETAIL, 400, "", {}, None)
    assert run()["reason"] == "HTTP 400"
    with pytest.raises(ValueError):
        decide(manager, path, data)


@pytest.mark.parametrize("transpose", [False, True])
def test_guide_table(transpose):
    pair = ("https://guide.example/page", "https://notice.example/page")

    def table(rows):
        return (
            "<table>"
            + "".join("<tr>" + "".join("<td>" + x + "</td>" for x in r) + "</tr>" for r in rows)
            + "</table>"
        )

    period = "2025년 12월 1일 10시 ~ 2026년 1월 2일 17시"
    prices = [["종목", "참가비", "접수기간"], ["하프", "30,000원", period], ["5K", "무료", period]]
    pages = {
        pair[0]: table([["대회명", "제7회 합성대회"], ["일시/장소", "2026년 4월 4일 8시 / 공원"]])
        + table(zip(*prices) if transpose else prices),
        pair[1]: "공지사항",
    }
    edition, rows, reason, _ = generic_snapshot("합성대회", pair, pages.__getitem__)
    assert edition == 7 and reason == ""
    assert rows["5K"]["fee"] == 0 and rows["하프"]["fee"] == 30000
    assert all(rows["하프"]["evidence"][k]["url"] == pair[0] for k in ("race", "start", "close", "fee"))


def test_guide_heading_and_separate_registration_grid():
    pair = ("https://guide.example/g", "https://guide.example/n")
    guide = """<h2>2027봄대회 마스터즈</h2><dl><dt>일시/장소</dt><dd>2027. 2. 28.(일) 08:00</dd></dl>
    <table><tr><th>종목</th><th>참가비</th></tr>
    <tr><td>풀코스(42.195km)</td><td>90,000원</td></tr>
    <tr><td>건강달리기</td><td>30,000원</td></tr></table>
    <table><tr><th>구분</th><th>기간</th><th>내용</th></tr>
    <tr><td rowspan="2">1차접수</td><td>10.12.(월) ~ 10.18.(일)</td><td>풀코스 신청</td></tr>
    <tr><td>10.19.(월) ~ 10.25.(일)</td><td>풀코스 결제기간</td></tr></table>"""
    pages = {pair[0]: guide, pair[1]: "공지"}
    edition, rows, reason, _ = generic_snapshot("봄대회", pair, pages.__getitem__)
    assert edition == 2027 and reason
    assert rows["풀코스(42.195km)"]["registration_periods"] == ["10.12.(월) ~ 10.18.(일)"]
    assert "start" not in rows["풀코스(42.195km)"]
    assert rows["건강달리기"]["race"].startswith("2027-02-28T08:00")


def test_changed_sources_editions_and_other_fields(race):
    run, manager, path, pages = race
    first = review(run())
    decide(
        manager, path, dict(target=1, key=first["key"], action="주최 측 오기입", choice=0, reason="요강 확인")
    )
    assert run()["status"] == "성공"
    second_url = DETAIL.replace("12388", "12389")
    pages[LIST] = pages[LIST].replace(DETAIL, second_url)
    pages[second_url] = NOTICE
    assert review(run())["key"] != first["key"]
    pages[second_url] = NOTICE + "<p>10K 참가비 60,000원</p>"
    assert {i["course"] for row in run()["observed"] for i in row["reviews"]} == {"5K", "10K"}
    pages.update({k: v.replace("제33회", "제34회") for k, v in pages.items()})
    assert review(run())["edition"] == 34
    pages[LIST] = pages[LIST].replace("제34회", "제35회")
    assert run()["status"] == "확인 필요"


@pytest.mark.parametrize("statuses", [[200], [302, 200], [400]])
def test_public_request_wire(monkeypatch, statuses):
    from email.message import Message
    import socket
    from src import public_http

    requests = []
    pending = iter(statuses)

    class Connection:
        headers = Message()

        def __init__(self, host, port, timeout):
            assert (host, port) == ("public.example", 443)

        def request(self, method, path, *, headers):
            assert headers == {"User-Agent": "TriTrack/1.0"}
            requests.append((method, path))

        def getresponse(self):
            self.status = next(pending)
            return self

        def getheader(self, name):
            assert name == "Location"
            return "/next"

        def read(self, n):
            return b"OK"

        def close(self):
            pass

    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))],
    )
    monkeypatch.setattr(public_http, "HTTPSConnection", Connection)
    url = "https://public.example/kor/index.do?menu_id=00001809"
    if statuses == [400]:
        with pytest.raises(HTTPError) as exc:
            public_http.request(url, 3)
        assert exc.value.code == 400
    else:
        assert public_http.request(url, 3) == ("OK", len(statuses))
    assert requests == [("GET", "/kor/index.do?menu_id=00001809")] + (
        [("GET", "/next")] if len(statuses) == 2 else []
    )


def test_repeat_conflict_without_delivery(race):
    from src.tritrack_delivery import deliver

    run, manager, path, pages = race
    original = review(run())
    assert review(run())["key"] == original["key"]
    decide(manager, path, dict(target=1, key=original["key"], action="판단 보류", reason="주최 측 확인 대기"))
    with closing(sqlite3.connect(path)) as db:
        sent = []
        deliver(
            db,
            "CFAKE",
            "fake",
            lambda *args: sent.append(args) or "success",
            schedule=race_enrollment.eligible(manager.path, db),
        )
        assert not sent and db.execute("SELECT count(*) FROM previews").fetchone() == (0,)
    pages[DETAIL] = HTTPError(DETAIL, 400, "", {}, None)
    result = run()
    assert [(f["url"], f["kind"]) for f in result["failures"]] == [(DETAIL, "HTTP 400")]


def test_saved_value_survives_open_review_and_missing_proof(race):
    run, manager, path, pages = race
    item = review(run())
    decide(
        manager,
        path,
        dict(target=1, key=item["key"], action="주최 측 오기입", choice=0, reason="대회일 비교"),
    )
    result = run()
    confirmed = next(r for r in result["confirmed"] if r["course"] == "5K")["start"]
    assert confirmed == "2025-12-31T10:00:00+09:00"
    pages[DETAIL] = NOTICE.replace("31일", "30일")
    changed = review(run())
    decide(
        manager,
        path,
        dict(target=1, key=changed["key"], revision=1, action="배치 오류", reason="수집 로직 확인"),
    )
    pages[DETAIL] = NOTICE.split("<p>*5km")[0]
    missing = run()
    assert review(missing)["kind"] == "자료 누락"
    assert next(r for r in missing["confirmed"] if r["course"] == "5K")["start"] == confirmed
    assert not any(review(missing)["valid"])
