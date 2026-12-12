"""Read-only navigation, scoped guide prices and existing private record layouts."""

import base64
from http.server import ThreadingHTTPServer
from io import BytesIO
import os
from pathlib import Path
import shutil
from threading import Thread
from urllib.error import HTTPError

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright
import pytest

from src.race_manager import Manager
from src.race_records import Records
from src.race_web import handler
from src.tritrack_public import generic_snapshot
from tests.test_personal_records import draft

NAME = "한강 달리기"
PAIR = ("https://example.org/guide", "https://example.org/notice")
GUIDE = """<main><h2>제2회 한강 달리기</h2><dl><dt>대회일시</dt><dd>2027년 5월 22일</dd>
<dt>접수마감</dt><dd>2027년 5월 10일</dd><dt>대회종목</dt><dd>5km,10km,하프,풀</dd>
<dt>참가비</dt><dd>5km,10km,하프 - 50,000원</dd>
<dt>기념품</dt><dd>풀 - 12,000원</dd></dl></main>"""


@pytest.mark.parametrize(
    "extra,courses",
    [
        ("", ["5km", "10km", "하프", "풀"]),
        ("<dt>코스</dt><dd>미정</dd>", ["5km", "10km", "하프", "풀"]),
        ("<dt>코스</dt><dd>10km</dd>", ["10km"]),
    ],
)
def test_official_prices(extra, courses):
    html = GUIDE.replace(
        "</dl>", extra + "<dt>참가비</dt><dd>10km - 60,000원</dd></dl>"
    )

    def parse(notice):
        return generic_snapshot(NAME, PAIR, dict(zip(PAIR, (html, notice))).__getitem__)

    _, rows, _, _ = parse(GUIDE.replace("제2회", "제1회"))
    assert list(rows) == ["공통", *courses]
    assert {c: r["fee"] for c, r in rows.items() if "fee" in r} == {
        c: 60000 if c == "10km" else 50000 for c in courses if c != "풀"
    }
    _, rows, reason, _ = parse(GUIDE.replace("5km,10km,하프 - 50", "10km - 45"))
    assert "fee" not in rows["10km"] and "불일치" in reason


def test_access_failure_and_unreadable_guide():
    def denied(url):
        raise HTTPError(url, 403, "Forbidden", {}, None)

    with pytest.raises(HTTPError) as failure:
        generic_snapshot(NAME, PAIR, denied)
    assert [check["status"] for check in failure.value.source_results] == ["HTTP 403", "HTTP 403"]
    edition, rows, reason, checks = generic_snapshot(
        NAME, PAIR, lambda _: "<main>대회요강 준비중</main>"
    )
    assert edition is None and rows == {} and "추출 실패" in reason
    assert all(check["status"] == "조회" for check in checks)


def sample(size, title):
    image = Image.new("RGB", size, "#e8eef8")
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, size[0], size[1] // 4), fill="#584682")
    draw.text((20, 12), title, fill="white", font_size=22)
    draw.line(
        [(0, size[1]), (size[0] // 2, size[1] // 2), (size[0], size[1] * 0.7)],
        fill="#799b86",
        width=9,
    )
    output = BytesIO()
    image.save(output, "JPEG")
    return base64.b64encode(output.getvalue()).decode()


@pytest.mark.parametrize("width", [390, 1280])
def test_existing_records_and_navigation(tmp_path, monkeypatch, width):
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path / "logs"))
    manager = Manager(tmp_path / "registry")
    records = Records(manager)
    assert records.list() == [] and records.applied() == set()
    assert not (tmp_path / "registry.records.sqlite").exists()
    landscape = sample((720, 400), "RACE DAY")
    portrait = sample((360, 540), "FINISH")
    for name, cert, photos in [
        ("한강 봄 달리기", None, [landscape, portrait]),
        ("강변 하프마라톤", landscape, [portrait]),
        ("가을 달리기", None, [landscape]),
    ]:
        data = dict(draft(), name=name, photos=photos, memo="결승선에서 남긴 기록")
        if cert:
            data["certificate"] = cert
        records.save(dict(records.preview(data), data=data))
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), handler(manager)
    ) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(
            viewport={"width": width, "height": 900}, reduced_motion="reduce"
        )
        db_path = tmp_path / "registry.records.sqlite"
        before = (db_path.read_bytes(), manager.path.read_bytes())
        requests = []
        page.on("request", lambda req: requests.append((req.method, req.url)))
        page.goto(f"http://127.0.0.1:{server.server_port}/#manage")
        nav = page.get_by_role("navigation", name="주 메뉴")
        page.locator('#filter button[value="마라톤"]').click()
        for route, label, path in [
            ("manage", "대회 관리", "targets"),
            ("dashboard", "Dashboard", "dashboard-targets"),
            ("records", "대회 기록", "records"),
        ]:
            for _ in range(2):
                with page.expect_response(lambda r: r.url.endswith("/api/" + path)):
                    nav.get_by_text(label, exact=True).click()
        expect(page.locator('#filter button[value="마라톤"]')).to_have_attribute(
            "aria-pressed", "true"
        )
        for name, kind in [
            ("강변 하프마라톤", "uploaded"),
            ("가을 달리기", "landscape"),
            ("한강 봄 달리기", "template"),
        ]:
            page.locator(".record-card").filter(has_text=name).click()
            hero = page.locator(".record-hero")
            expect(hero).to_be_visible()
            grid = page.locator(".record-detail")
            geometry = grid.evaluate("""async e=>{
              await Promise.all(Array.from(e.querySelectorAll("img"), image=>image.decode()));
              const box=n=>n.getBoundingClientRect(), cert=box(e.querySelector('.detail-certificate').firstChild);
              const original=e.cloneNode(true);
              original.classList.remove("record-detail");
              const frame=original.querySelector(".detail-certificate");
              frame.replaceWith(frame.firstChild);
              e.parentNode.append(original);
              const baseline=box(original.firstChild);
              original.remove();
              return [cert.width/baseline.width,
                box(e).top-box(e.previousElementSibling).bottom,
                box(e.nextElementSibling).top-box(e).bottom, document.documentElement.scrollWidth<=innerWidth, cert.height/baseline.height];
            }""")
            assert (
                abs(geometry[0] - (0.7 if width > 700 else 1)) < 0.01 and geometry[1] >= 16 and geometry[3]
            ), geometry
            if kind != "uploaded" and width > 700:
                assert abs(geometry[4] - 0.7) < 0.015, geometry
            assert geometry[2] == (18 if width > 700 else 0)
            for index in range(2 if kind == "template" else 1):
                if index:
                    page.locator(".thumb").nth(index).click()
                ratio = hero.evaluate(
                    "async e=>{await e.decode();return [e.clientWidth/e.clientHeight,e.naturalWidth/e.naturalHeight]}"
                )
                assert abs(ratio[0] - ratio[1]) < 0.01
            if capture := os.getenv("TT_DETAIL_CAPTURES"):
                page.evaluate("Promise.all(Array.from(document.images,i=>i.decode()))")
                page.screenshot(
                    path=Path(capture) / f"{width}-{kind}.png", full_page=True
                )
            with page.expect_response(lambda r: r.url.endswith("/api/records")):
                page.locator('#personal a[href="#records"]').click()
        cards = page.locator(".record-card")
        expect(cards).to_have_count(3)
        held = []
        page.route("**/api/records", lambda route: held.append(route))
        menu = nav.get_by_text("대회 기록", exact=True)
        menu.click()
        expect(cards).to_have_count(3)
        menu.click()
        for _ in range(100):
            if len(held) == 2:
                break
            page.wait_for_timeout(10)
        held[1].fulfill(json=[dict(records.list()[0], name="최신 기록")])
        expect(cards).to_have_count(1)
        held[0].fulfill(json=[])
        expect(cards).to_contain_text("최신 기록")
        page.unroute("**/api/records")
        page.route(
            "**/api/records",
            lambda route: route.fulfill(status=503, json={"error": "임시 오류"}),
        )
        menu.click()
        expect(page.get_by_role("alert")).to_contain_text("임시 오류")
        expect(cards).to_contain_text("최신 기록")
        assert all(method == "GET" for method, _ in requests)
        assert before == (db_path.read_bytes(), manager.path.read_bytes())
        browser.close()
        server.shutdown()


def test_registration_and_scheduled_collection(tmp_path, monkeypatch):
    import json
    import sqlite3
    from contextlib import closing
    from threading import Event
    from src import tritrack

    registry, production = tmp_path / "registry", tmp_path / "batch"
    manager = Manager(registry)
    monkeypatch.setenv("TRITRACK_TEST_REGISTRY_DB", str(registry))
    monkeypatch.setenv("TRITRACK_TEST_BATCH_DB", str(production))
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path / "logs"))
    monkeypatch.delenv("TRITRACK_APPROVED_TEST_CHANNEL", raising=False)
    calls = []

    def reader(url):
        calls.append(url)
        return GUIDE if url == PAIR[0] else ""

    monkeypatch.setattr("src.public_http.PublicReader", lambda: reader)
    args = ["--test-collection", "--live", "--production-db", str(production)]
    collect = tritrack.main
    collect(args + ["--import-targets", str(registry)])
    done = Event()

    def immediate(*args, **kwargs):
        collect(*args, **kwargs)
        done.set()

    monkeypatch.setattr(tritrack, "main", immediate)

    def collected_rows():
        with closing(sqlite3.connect(production)) as db:
            rows = json.loads(db.execute("SELECT details FROM editions").fetchone()[0])
        for row in rows.values():
            for proof in row.get("evidence", {}).values():
                proof.pop("at", None)
        return rows

    with ThreadingHTTPServer(
        ("127.0.0.1", 0), handler(manager, production)
    ) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page()
        page.goto(f"http://127.0.0.1:{server.server_port}/#manage")
        for key, value in zip(("name", "guide", "notice"), (NAME, *PAIR)):
            page.locator(f"#editor [name={key}]").fill(value)
        page.locator("#save").click()
        assert done.wait(10)
        initial = collected_rows()
        assert calls == list(PAIR)
        collect(args + ["--registry-db", str(registry), "--trigger", "scheduled"])
        assert calls == list(PAIR) * 2
        assert collected_rows() == initial
        assert {key: row.get("fee") for key, row in initial.items()} == {
            "공통": None,
            "5km": 50000,
            "10km": 50000,
            "하프": 50000,
            "풀": None,
        }
        browser.close()
        server.shutdown()


@pytest.mark.parametrize(
    "route,endpoint,label,content",
    [
        ("manage", "targets", "대회 관리", "#rows"),
        ("dashboard", "dashboard-targets", "Dashboard", "#personal"),
    ],
)
def test_target_refresh_order_and_failure(
    tmp_path, monkeypatch, route, endpoint, label, content
):
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path / "logs"))
    manager = Manager(tmp_path / "registry")
    manager.save(NAME, *PAIR, True, sport="마라톤")
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), handler(manager)
    ) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page()
        base = f"http://127.0.0.1:{server.server_port}"
        page.goto(f"{base}/#{route}")
        region = page.locator(content)
        expect(region).to_contain_text(NAME)
        if route == "manage":
            page.locator('#filter button[value="마라톤"]').click()
        data = page.request.get(f"{base}/api/{endpoint}").json()
        held = []
        path = "**/api/" + endpoint
        page.route(path, lambda req: held.append(req))
        menu = page.get_by_role("navigation", name="주 메뉴").get_by_text(
            label, exact=True
        )
        menu.click()
        menu.click()
        for _ in range(100):
            if len(held) == 2:
                break
            page.wait_for_timeout(10)
        expect(region).to_contain_text(NAME)
        held[1].fulfill(json=[dict(data[0], name="최신 대회")])
        expect(region).to_contain_text("최신 대회")
        held[0].fulfill(json=[])
        page.unroute(path)
        page.route(
            path, lambda req: req.fulfill(status=503, json={"error": "조회 오류"})
        )
        menu.click()
        expect(page.get_by_text("재조회 실패 · 조회 오류", exact=True)).to_be_visible()
        expect(region).to_contain_text("최신 대회")
        page.unroute(path)
        menu.click()
        expect(region).to_contain_text(NAME)
        expect(page.get_by_text("재조회 실패 · 조회 오류", exact=True)).to_have_count(0)
        if route == "manage":
            expect(page.locator('#filter button[value="마라톤"]')).to_have_attribute(
                "aria-pressed", "true"
            )
        assert not (tmp_path / "registry.records.sqlite").exists()
        browser.close()
        server.shutdown()


def test_table_course_fallback():
    html = """<h2>2027한강 달리기</h2><p>일시/장소 2027. 2. 28.(일) 08:00</p>
    <table><tr><th>대회종목</th><td>5km,10km,하프,풀</td></tr>
    <tr><th>참가비</th><td>5km,10km,하프 - 50,000원</td></tr></table>"""

    def parse(body):
        _, rows, _, _ = generic_snapshot(
            NAME, PAIR, dict(zip(PAIR, (body, ""))).__getitem__
        )
        return {c: r.get("fee") for c, r in rows.items()}

    assert parse(html) == {"5km": 50000, "10km": 50000, "하프": 50000, "풀": None}
    assert parse(
        html
        + "<table><tr><th>종목</th><th>참가비</th></tr><tr><td>10km</td><td>35,000원</td></tr></table>"
    ) == {"10km": 35000}


def test_fallback_stops_at_another_event():
    html = GUIDE.replace("대회종목", "등록 부문") + """
    <dl><dt>대회명</dt><dd>인근 하프 대회</dd>
    <dt>대회종목</dt><dd>10km</dd></dl>"""
    _, rows, _, _ = generic_snapshot(
        NAME, PAIR, dict(zip(PAIR, (html, ""))).__getitem__
    )
    assert set(rows) == {"공통"}
