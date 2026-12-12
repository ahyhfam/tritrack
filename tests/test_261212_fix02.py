"""Exercise detail photos and certificates through the record list and thumbnails."""

import base64
from io import BytesIO
import os
from pathlib import Path
import shutil
from http.server import ThreadingHTTPServer
from threading import Thread

from PIL import Image
import pytest
from playwright.sync_api import expect, sync_playwright

from src import race_web
from src.race_manager import Manager
from src.race_records import Records
from tests.test_261212 import sample
from tests.test_personal_records import draft


@pytest.mark.parametrize("width", [320, 390, 800, 1280])
def test_detail_gallery(tmp_path, monkeypatch, width):
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path / "logs"))
    manager = Manager(tmp_path / "registry")
    records = Records(manager)
    sizes = [(900, 500), (500, 900), (100, 60)]
    photos = [
        sample(size, label) for size, label in zip(sizes, ["START", "FINISH", "RUN"])
    ]
    # Store the portrait sideways with camera orientation 6, as a phone JPEG may arrive.
    with Image.open(BytesIO(base64.b64decode(photos[1]))) as portrait:
        encoded = BytesIO()
        exif = Image.Exif()
        exif[274] = 6
        portrait.transpose(Image.Transpose.ROTATE_90).save(encoded, "JPEG", exif=exif)
        photos[1] = base64.b64encode(encoded.getvalue()).decode()
    ids = {}
    for kind in ("template", "uploaded"):
        data = dict(
            draft(), name="한강 가상 대회", memo="개발용 가상 기록", photos=photos
        )
        if kind == "uploaded":
            data["certificate"] = sample((500, 800), "RESULT")
        ids[kind] = records.save(dict(records.preview(data), data=data))

    baseline = os.getenv("TT_FIX02_BASE_ASSETS")
    output = os.getenv("TT_FIX02_CAPTURES")
    assets = race_web.ASSETS
    previous = {}
    with ThreadingHTTPServer(
        ("127.0.0.1", 0), race_web.handler(manager)
    ) as server, sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"))
        for stage in (["before", "after"] if baseline else ["after"]):
            monkeypatch.setattr(
                race_web, "ASSETS", Path(baseline) if stage == "before" else assets
            )
            page = browser.new_page(
                viewport={"width": width, "height": 900}, reduced_motion="reduce"
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/#records")
            for kind, key in ids.items():
                page.locator(f'.record-card[href="#record/{key}"]').click()
                hero = page.locator(".record-hero")
                for index, (nw, nh) in enumerate(sizes):
                    page.locator(".thumb").nth(index).click()
                    expect(hero).to_have_attribute(
                        "src", f"/record-photo/{key}/{index}"
                    )
                    page.evaluate(
                        "Promise.all(Array.from(document.images, i=>i.decode()))"
                    )
                    layout = page.locator(".record-detail").evaluate("""g=>{
                        const rect=e=>{const r=e.getBoundingClientRect();return [r.x+scrollX,r.y+scrollY,r.width,r.height]};
                        const photo=g.querySelector('.record-hero'), card=g.querySelector('.detail-photos');
                        return {cert:rect(g.querySelector('.detail-certificate').firstElementChild),
                            photo:rect(photo),card:rect(card), fit:getComputedStyle(photo).objectFit,
                            grid:rect(g), buttons:rect(g.nextElementSibling), overflow:document.documentElement.scrollWidth>innerWidth}
                    }""")
                    if output and index < 2:
                        page.locator("#personal").screenshot(
                            animations="disabled",
                            path=Path(output) / f"{width}-{kind}-{index}-{stage}.png",
                        )
                    if stage == "before":
                        previous[kind, index] = layout
                        continue
                    x, y, w, h = layout["photo"]
                    cx, cy, cw, ch = layout["card"]
                    assert not layout["overflow"] and layout["fit"] == "contain"
                    assert w / h == pytest.approx(nw / nh, abs=0.015)
                    assert w <= nw + 1 and h <= nh + 1
                    assert x > cx and x + w < cx + cw and y >= cy and y + h <= cy + ch
                    assert x + w / 2 == pytest.approx(cx + cw / 2, abs=1)
                    grid = layout["grid"]
                    gap = layout["buttons"][1] - grid[1] - grid[3]
                    assert gap == pytest.approx(18 if width > 700 else 0, abs=1)
                    if width > 700:
                        assert h <= 301
                        if index == 1:
                            assert h == pytest.approx(300, abs=1)
                        if index == 0:
                            actions = layout["buttons"]
                        assert layout["buttons"] == actions
                        if baseline:
                            assert layout["cert"] == previous[kind, index]["cert"]
                            assert (cx, cw) == (
                                previous[kind, index]["card"][0],
                                previous[kind, index]["card"][2],
                            )
                    else:
                        assert layout["cert"][0] == pytest.approx(cx, abs=0.1)
                        assert layout["cert"][2] == pytest.approx(cw, abs=0.1)
                        if index == 1:
                            assert h > 300
                    expect(page.locator(".race-memo")).to_contain_text(
                        "개발용 가상 기록"
                    )
                page.locator('#personal a[href="#records"]').click()
                expect(page.locator(".record-card")).to_have_count(2)
            page.close()
        browser.close()
        server.shutdown()
