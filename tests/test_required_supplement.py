from contextlib import closing
from datetime import datetime
from http.server import ThreadingHTTPServer
from pathlib import Path
import sqlite3
from shutil import which
from threading import Thread
from uuid import uuid4

import pytest

from src import instagram, public_http, tritrack_public
from src.cherry_source import KST
from src.race_enrollment import eligible
from src.race_manager import Manager
from src.race_manual import Manual
from src.race_web import handler
from src.tritrack import batch, setup
from tests.test_registration_dates import GUIDE

NAME = "대구마라톤"
PROFILE = "https://www.instagram.com/daegu_test"
PAIR = ("https://daegu.example/guide", "https://daegu.example/news")
CAPTION = "2027 대구마라톤 접수 안내\n1차접수 풀코스 신청기간: 2026년 10월 12일 ~ 2026년 10월 18일"


@pytest.fixture
def registry(tmp_path, monkeypatch):
    monkeypatch.setattr("src.race_manager.resolve_public", lambda _: None)
    manager = Manager(tmp_path / "registry")
    path = tmp_path / "batch"
    Path(str(path) + ".lock").touch()
    target = manager.save(NAME, *PAIR, True, instagram=PROFILE)
    calls = []
    pages = dict(zip(PAIR, (GUIDE.replace("봄대회", NAME), "<p>대회 공지</p>")))

    def read(url):
        calls.append(url)
        if url not in pages:
            raise TimeoutError
        return pages[url]

    monkeypatch.setattr(public_http, "PublicReader", lambda: read)
    with closing(sqlite3.connect(path)) as db:
        setup(db, "production", [])
    return manager, path, target, calls, pages


def feed(monkeypatch, caption):
    calls = []

    def page(profile, lo, hi, cursor, limit):
        calls.append((profile, lo, hi, cursor, limit))
        if caption is None:
            return [], None
        return [
            dict(
                id="123",
                username="daegu_test",
                caption=caption,
                timestamp=datetime.fromtimestamp(hi, KST).isoformat(),
                permalink="https://www.instagram.com/p/Daegu/",
            )
        ], None

    monkeypatch.setattr(instagram, "media_page", page)
    return calls


@pytest.mark.parametrize(
    "caption,expected",
    [
        (CAPTION, "2026-10-12"),
        (None, "10-12"),
        (CAPTION.replace("2027", "2025"), "10-12"),
        ("2027 부산마라톤 안내\n" + CAPTION, "10-12"),
        (CAPTION.replace("풀코스", "다른코스"), "10-12"),
        (CAPTION.replace("12일", "13일"), "충돌"),
    ],
)
def test_daegu_manual_and_scheduled(registry, monkeypatch, caption, expected):
    manager, path, target, web, _ = registry
    api = feed(monkeypatch, caption)
    manual = Manual(manager, path)
    token = str(uuid4())
    (preview,) = manual.preview([target, target], token)
    assert len(api) == 1 and web == list(PAIR)
    period = next(r for r in preview["observed"] if r["course"] == "풀코스")[
        "registration_dates"
    ][0]
    if expected == "충돌":
        assert "불일치" in period["issue"] and period["year_source"].endswith("/Daegu/")
    else:
        assert period["start"] == expected
    manual.cancel(token)
    assert not manager.view()[0]["history"]
    with closing(sqlite3.connect(path)) as db:
        assert (
            not db.execute("SELECT * FROM editions").fetchall()
            and not db.execute("SELECT * FROM previews").fetchall()
        )
        batch(db, True, targets=eligible(manager.path, db))
        assert len(api) == 2
        if expected == "2026-10-12":
            assert db.execute("SELECT count(*) FROM editions").fetchone() == (1,)
        else:
            assert not db.execute("SELECT * FROM previews").fetchall()


def test_selected_only_browser(registry, monkeypatch):
    from playwright.sync_api import sync_playwright, expect

    manager, path, target, calls, pages = registry
    feed(monkeypatch, CAPTION)
    manager.save(
        "선택 안 함", "https://untouched.example/g", "https://untouched.example/n", True
    )
    manager.save(
        "비활성", "https://disabled.example/g", "https://disabled.example/n", False
    )
    manager.save(
        "수집 실패", "https://failed.example/g", "https://failed.example/n", True
    )
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(manager, path)) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:
            with sync_playwright() as driver:
                browser = driver.chromium.launch(executable_path=which("chromium"))
                page = browser.new_page()
                page.goto(f"http://127.0.0.1:{server.server_port}")
                expect(
                    page.get_by_role("checkbox", name="비활성 선택")
                ).to_be_disabled()
                page.get_by_role("checkbox", name=NAME + " 선택").check()
                page.get_by_role("checkbox", name="수집 실패 선택").check()
                page.locator("#refresh").click()
                expect(page.locator("#observations")).to_contain_text("2026-10-12")
                expect(page.locator("#observations")).to_contain_text("TimeoutError")
                page.locator("#cancelPreview").click()
                assert not manager.view()[0]["history"]
                page.locator("#refresh").click()
                page.locator("#confirmPreview").click()
                expect(page.locator("#message")).to_contain_text(
                    "1개 대회 수동 확인 저장"
                )
                page.get_by_role("link", name=NAME, exact=True).click()
                expect(page.locator("#details")).to_contain_text("2026-10-18")
                browser.close()
        finally:
            server.shutdown()
            thread.join()
    assert (
        calls
        == list((*PAIR, "https://failed.example/g", "https://failed.example/n")) * 2
    )
    assert [len(t["history"]) for t in manager.view()] == [1, 0, 0, 0]
    with closing(sqlite3.connect(path)) as db:
        assert (
            not db.execute("SELECT * FROM editions").fetchall()
            and not db.execute("SELECT * FROM deliveries").fetchall()
        )


def test_required_only(registry, monkeypatch):
    manager, path, target, web, pages = registry
    pages[PAIR[0]] = pages[PAIR[0]].replace(
        "10.12.(월) ~ 10.18.(일)", "2026.10.12.(월) ~ 2026.10.18.(일)"
    )
    api = feed(monkeypatch, CAPTION)
    Manual(manager, path).preview([target], str(uuid4()))
    assert not api
    ed, rows, _, _ = tritrack_public.generic_snapshot(NAME, PAIR, pages.__getitem__)
    assert instagram.complete(ed, rows)
    rows["풀코스"].pop("fee")
    assert instagram.complete(ed, rows)  # 261208TT001U_FIX03: 참가비는 선택 참고값이다.
    rows["풀코스"]["field_status"] = {"fee": "해당 없음"}
    assert instagram.complete(ed, rows)


def test_conflict_preserves_previous_and_delivery_count(registry, monkeypatch):
    manager, path, target, _, pages = registry
    feed(monkeypatch, CAPTION)
    with closing(sqlite3.connect(path)) as db:
        batch(db, True, targets=eligible(manager.path, db), channel="CFAKE")
        first = db.execute(
            "SELECT details FROM editions WHERE target=?", (target,)
        ).fetchone()
        count = db.execute("SELECT count(*) FROM deliveries").fetchone()
        assert first and count == (1,)

        def changed(profile, lo, hi, cursor, limit):
            return [
                dict(
                    id="222",
                    username="daegu_test",
                    caption=CAPTION.replace("12일", "14일"),
                    timestamp=datetime.fromtimestamp(hi, KST).isoformat(),
                    permalink="https://www.instagram.com/p/Changed/",
                )
            ], None

        monkeypatch.setattr(instagram, "media_page", changed)
        batch(db, True, targets=eligible(manager.path, db), channel="CFAKE")
        assert (
            db.execute(
                "SELECT details FROM editions WHERE target=?", (target,)
            ).fetchone()
            == first
        )
        assert db.execute("SELECT count(*) FROM deliveries").fetchone() == count
        assert (
            "불일치"
            in db.execute(
                "SELECT reason FROM targets WHERE id=?", (target,)
            ).fetchone()[0]
        )


def test_missing_profile_or_permissions_keeps_web(registry, monkeypatch):
    manager, path, target, calls, _ = registry

    def denied(*args):
        raise PermissionError()

    monkeypatch.setattr(instagram, "media_page", denied)
    (preview,) = Manual(manager, path).preview([target], str(uuid4()))
    assert preview["edition"] == 2027 and "접수 연도 미확인" in preview["issues"]
    assert "권한" in manager.view()[0]["instagram_status"]
    manager.save(NAME, *PAIR, True, target=target, instagram="")
    monkeypatch.setattr(
        instagram, "media_page", lambda *args: pytest.fail("미등록 조회")
    )
    (preview,) = Manual(manager, path).preview([target], str(uuid4()))
    assert preview["edition"] == 2027 and calls == list(PAIR) * 2
