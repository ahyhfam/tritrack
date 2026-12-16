"""Check the detail card against its visible neighbours and the prior release."""

import os
import re
from pathlib import Path
import shutil
from http.server import ThreadingHTTPServer
from threading import Thread

import pytest
from playwright.sync_api import expect, sync_playwright

from src import race_web
from src.race_manager import Manager
from src.race_records import Records
from tests.test_261212 import sample
from tests.test_personal_records import draft


@pytest.mark.parametrize("width", [800, 1280, 390])
def test_certificate_card(tmp_path, monkeypatch, width):
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path / "logs"))
    manager = Manager(tmp_path / "registry")
    records = Records(manager)
    photos = [sample((900, 500), "START"), sample((500, 900), "FINISH")]
    large, small = sample((600, 1200), "RESULT"), sample((120, 60), "RUN")
    cases = [
        ("template", None, "가상 기록", photos),
        ("large", large, "가상 기록", photos),
        ("long", large, "기록\n" * 24, photos),
        ("no-memo", large, "", photos),
        ("small", small, "가상 기록", photos),
        ("empty", small, "", []),
        ("memo-only", large, "가상 기록", []),
        ("long-memo-only", large, "기록\n" * 26, []),
        ("memo-template", None, "가상 기록", []),
    ]
    ids = {}
    for kind, cert, memo, gallery in cases:
        data = dict(draft(), name="한강 가상 기록", memo=memo, photos=gallery)
        if cert:
            data["certificate"] = cert
        ids[kind] = records.save(dict(records.preview(data), data=data))

    baseline = os.getenv("TT_FIX03_BASE")
    output = os.getenv("TT_FIX03_CAPTURES")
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
            for kind, cert, memo, gallery in cases:
                page.locator(f'.record-card[href="#record/{ids[kind]}"]').click()
                frame = page.locator(".detail-certificate")
                frame.wait_for()
                if stage == "after" and cert and width > 700:
                    expect(frame).to_have_attribute("style", re.compile(r"--upload-limit:"))
                for index in range(len(gallery) or 1):
                    if gallery:
                        page.locator(".thumb").nth(index).click()
                        expect(page.locator(".record-hero")).to_have_attribute(
                            "src", f"/record-photo/{ids[kind]}/{index}"
                        )
                    page.evaluate(
                        "Promise.all(Array.from(document.images,i=>i.decode()))"
                    )
                    geo = frame.evaluate("""f=>{
                        const rect=e=>{const r=e.getBoundingClientRect();return [r.x+scrollX,r.y+scrollY,r.width,r.height]};
                        const right=Array.from(f.nextElementSibling.children,rect);
                        const display=f.querySelector('.uploaded-certificate img')||f.firstElementChild;
                        return {frame:rect(f),display:rect(display),right,overflow:document.documentElement.scrollWidth>innerWidth};
                    }""")
                    assert not geo["overflow"]
                    shot = None
                    if output and kind == "large" and index == 0:
                        shot = page.locator("main").screenshot(
                            path=Path(output) / f"{width}-{stage}.png",
                            animations="disabled",
                        )
                    if stage == "before":
                        previous[kind, index] = (geo, shot)
                        continue
                    if baseline:
                        old, old_shot = previous[kind, index]
                        assert old["right"] == geo["right"]
                        if width <= 700:
                            assert old == geo and old_shot == shot
                        elif kind in ("template", "small"):
                            assert geo["display"][2:] == pytest.approx(
                                old["display"][2:], abs=0.1
                            )
                        elif kind == "large":
                            assert geo["display"][3] > old["display"][3]
                            assert geo["frame"] == old["frame"]
                            print(width, old["display"][2:], geo["display"][2:])
                    if width > 700:
                        x, y, w, h = geo["frame"]
                        ix, iy, iw, ih = geo["display"]
                        assert (
                            x < ix and ix + iw < x + w and y < iy and iy + ih <= y + h
                        )
                        assert ix + iw / 2 == pytest.approx(x + w / 2, abs=1)
                        if geo["right"]:
                            first, last = geo["right"][0], geo["right"][-1]
                            assert y == pytest.approx(first[1], abs=0.1)
                            if kind in ("memo-only", "memo-template"):
                                assert h > last[3]
                                assert h - ih < 40  # Only the normal border and padding.
                                if kind == "memo-only":
                                    assert ih == pytest.approx(frame.locator(".certificate-size-reference").bounding_box()["height"] * 1.3, abs=1)
                            else:
                                assert y + h == pytest.approx(last[1] + last[3], abs=0.1)
                        if kind == "large":
                            large_size = (iw, ih)
                        if kind == "long":
                            assert ih >= large_size[1]
                        if kind == "no-memo":
                            assert ih <= large_size[1]
                        if kind in ("small", "empty"):
                            assert (iw, ih) == (120, 60)
                        if kind == "empty":
                            assert h < 110
                page.locator('#personal a[href="#records"]').click()
            page.close()
        browser.close()
        server.shutdown()
