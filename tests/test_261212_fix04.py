import base64
import os
from http.server import ThreadingHTTPServer
from pathlib import Path
import shutil
from threading import Thread

from playwright.sync_api import expect, sync_playwright
import pytest

from src.race_manager import Manager
from src.race_web import handler
from tests.record_calendar_helper import choose_date
from tests.test_261212 import sample


@pytest.mark.parametrize("width,touch", [(800, False), (1280, False), (390, True), (820, True)])
def test_registration_calendar_and_preview(tmp_path, monkeypatch, width, touch):
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path / "logs"))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(Manager(tmp_path / "registry"))) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=os.getenv("TT_CHROME") or shutil.which("chromium"))
        page = browser.new_page(viewport={"width": width, "height": 900}, has_touch=touch)
        page.goto(f"http://127.0.0.1:{server.server_port}/#records")
        page.get_by_role("link", name="＋ 기록 등록").click()
        form = page.locator("#personal form")
        native = form.locator("input[name=date]")
        capabilities = page.evaluate("""() => ({
            width: innerWidth,
            touchPoints: navigator.maxTouchPoints,
            finePointer: matchMedia('(pointer: fine)').matches,
            coarsePointer: matchMedia('(any-pointer: coarse)').matches,
            hover: matchMedia('(hover: hover)').matches,
        })""")
        trigger = form.locator(".calendar-trigger")
        assert (capabilities["touchPoints"] > 0) == touch, capabilities
        assert native.is_visible() == touch, capabilities
        assert trigger.is_visible() != touch, capabilities
        choose_date(page, "2026-12-31")
        for key, value in dict(name="가상 겨울 달리기", course="10 km", net="00:50:00", memo="합성 기록").items():
            form.locator(f"[name={key}]").fill(value)
        preview = page.locator(".new-record-preview")
        upload = form.locator("[name=certificate]")
        frame = preview.locator(".uploaded-certificate")
        output = os.getenv("TT_FIX04_CAPTURES")
        for w, h in [(1200, 600), (600, 1200), (120, 60)]:
            upload.set_input_files(dict(name="sample.jpg", mimeType="image/jpeg", buffer=base64.b64decode(sample((w, h), "RUN"))))
            img = frame.locator("img")
            expect(img).to_have_js_property("naturalWidth", w)
            box, pic = frame.bounding_box(), img.bounding_box()
            assert pic["width"] <= min(w, box["width"]) + 0.1
            assert pic["height"] <= min(h, box["height"]) + 0.1
            assert pic["width"]/pic["height"] == pytest.approx(w/h, abs=.01)
            for axis, dim in [("x", "width"), ("y", "height")]:
                assert pic[axis]+pic[dim]/2 == pytest.approx(box[axis]+box[dim]/2, abs=1)
            if w == 1200:
                first = box
            else:
                assert (box["width"], box["height"]) == (first["width"], first["height"])
            if h == 1200 and output and width == 1280:
                page.locator("main").screenshot(path=Path(output)/"PC-preview.png")
            form.get_by_role("button", name="기록증 제거").click()
            expect(preview.locator(".record-certificate")).to_be_visible()
        form.get_by_role("button", name="기록 등록", exact=True).click()
        edit = page.get_by_role("link", name="기록 수정", exact=True)
        edit.click()
        expect(native).to_have_value("2026-12-31")
        assert native.is_visible() == touch, capabilities
        assert trigger.is_visible() != touch, capabilities
        if not touch:
            trigger = form.locator(".calendar-trigger")
            trigger.click(position={"x": 8, "y": 10})
            day = page.get_by_role("button", name="2026-12-31", exact=True)
            expect(day).to_be_focused()
            assert min(day.bounding_box()[dim] for dim in ("width","height")) >= 40
            if output and width == 1280:
                page.screenshot(path=Path(output)/"PC-calendar.png")
            page.keyboard.press("ArrowRight")
            page.keyboard.press("Escape")
            expect(trigger).to_be_focused()
            expect(native).to_have_value("2026-12-31")
            trigger.click(position={"x": int(trigger.bounding_box()["width"])-12, "y": 12})
            page.keyboard.press("ArrowRight")
            page.keyboard.press("Enter")
            expect(native).to_have_value("2027-01-01")
            form.get_by_role("button", name="미리보기").click()
            form.get_by_role("button", name="변경사항 저장").click()
            edit.wait_for()
            page.reload()
            edit.click()
            expect(native).to_have_value("2027-01-01")
        browser.close()
        server.shutdown()
