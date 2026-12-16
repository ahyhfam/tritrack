"""Compare private record detail images against the same record's template."""
import os
from pathlib import Path
import shutil
from http.server import ThreadingHTTPServer
from threading import Thread

import pytest
from playwright.sync_api import sync_playwright

from src.race_manager import Manager
from src.race_records import Records
from src.race_web import handler
from tests.test_261212 import sample
from tests.test_personal_records import draft


@pytest.mark.parametrize("width", [390, 800, 1280])
def test_upload_fits_detail_template(tmp_path, monkeypatch, width):
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path / "logs"))
    manager = Manager(tmp_path / "registry")
    records = Records(manager)
    photo = sample((720, 400), "RACE DAY")
    cases = {"template": None, "landscape": (1200, 600), "portrait": (600, 1200), "small": (120, 60)}
    ids = {}
    for kind, size in cases.items():
        data = dict(draft(), name="한강 가상 기록", photos=[photo], memo="개발용 가상 기록")
        if size:
            data["certificate"] = sample(size, "FINISH")
        ids[kind] = records.save(dict(records.preview(data), data=data))

    with ThreadingHTTPServer(("127.0.0.1", 0), handler(manager)) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        page = browser.new_page(viewport={"width": width, "height": 900}, reduced_motion="reduce")
        base = f"http://127.0.0.1:{server.server_port}/"
        for kind, size in cases.items():
            page.goto(base + "#records")
            page.locator(f'.record-card[href="#record/{ids[kind]}"]').click()
            grid = page.locator(".record-detail")
            grid.wait_for()
            page.evaluate("Promise.all(Array.from(document.images, i=>i.decode()))")
            geometry = grid.evaluate("""e=>{
                const rect=n=>{const r=n.getBoundingClientRect();return [r.x,r.y,r.width,r.height]};
                const cert=e.querySelector('.detail-certificate').firstElementChild;
                return {box:rect(cert),image:rect(cert.querySelector('img')),
                    frame:rect(cert.parentElement),link:cert.querySelector("a") ? rect(cert.querySelector("a")) : null,
                    photo:rect(e.querySelector('.record-hero')),action:rect(e.nextElementSibling),
                    overflow:document.documentElement.scrollWidth>innerWidth};
            }""")
            assert not geometry["overflow"]
            if kind == "template":
                reference = geometry
            elif width > 700:
                assert geometry["box"][2] == pytest.approx(reference["box"][2], abs=.1)
                assert geometry["photo"] == reference["photo"]
                assert geometry["action"] == reference["action"]
                x, y, w, h = reference["box"]
                ix, iy, iw, ih = geometry["image"]
                _, fy, _, fh = geometry["frame"]
                bottom_space = iy - fy
                if geometry["link"]:
                    bottom_space += geometry["link"][3] + 4
                available = fy + fh - bottom_space - iy
                scale = min(1, w / size[0], available / size[1])
                assert (iw, ih) == pytest.approx((size[0]*scale, size[1]*scale), abs=1)
                assert ix+iw/2 == pytest.approx(x+w/2, abs=1)
            else:
                x, _, w, _ = geometry["box"]
                ix, _, iw, ih = geometry["image"]
                assert w == pytest.approx(reference["box"][2], abs=.1)
                assert x < ix and ix+iw < x+w
                assert iw <= size[0] and iw/ih == pytest.approx(size[0]/size[1], abs=.01)
            if output := os.getenv("TT_FIX01_CAPTURE"):
                print(width, kind, geometry)
                grid.screenshot(animations="disabled", path=Path(output) / f"{width}-{kind}.png")
        browser.close()
        server.shutdown()
