"""Measure bytes at the browser's actual private record API boundary."""
import base64
from http.server import ThreadingHTTPServer
from io import BytesIO
from pathlib import Path
import shutil
from threading import Thread

from PIL import Image
import pytest

from tests.record_calendar_helper import choose_date
from src.race_manager import Manager
from src.race_web import handler


def upload(name, fmt, size, orientation=None):
    image = Image.new("RGB", size, "white")
    image.paste("blue", (0, 0, 60, 60))
    options = {}
    if orientation:
        exif = Image.Exif()
        exif[274] = orientation
        options["exif"] = exif
    stream = BytesIO()
    image.save(stream, fmt, **options)
    return dict(name=name, mimeType="image/"+fmt.lower(), buffer=stream.getvalue())


@pytest.mark.parametrize("engine", ["chromium", "webkit"])
@pytest.mark.parametrize("width", [1280, 320])
def test_actual_attachment_payload(tmp_path, monkeypatch, engine, width):
    pw = pytest.importorskip("playwright.sync_api")
    expect = pw.expect
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path/"logs"))
    with pw.sync_playwright() as driver:
        browser_type = getattr(driver, engine)
        if engine == "webkit" and not Path(browser_type.executable_path).is_file():
            pytest.skip("Playwright WebKit executable unavailable")
        args = dict(executable_path=shutil.which("chromium"), args=["--no-sandbox"]) if engine=="chromium" else {}
        browser = browser_type.launch(**args)
        with ThreadingHTTPServer(("127.0.0.1", 0), handler(Manager(tmp_path/"registry"))) as server:
            Thread(target=server.serve_forever, daemon=True).start()
            base = f"http://127.0.0.1:{server.server_port}/"
            page = browser.new_page(viewport={"width":width, "height":850}, has_touch=width==320)
            page.add_init_script("""for(const prop of ['naturalWidth','naturalHeight']){
                const original=Object.getOwnPropertyDescriptor(HTMLImageElement.prototype,prop).get;
                Object.defineProperty(HTMLImageElement.prototype,prop,{get(){return Math.floor(original.call(this)/2);}});
            }""")
            page.goto(base+"#records")
            new = page.get_by_role("link", name="＋ 기록 등록")
            new.click()
            cancel = page.get_by_role("link",name="취소",exact=True)
            expect(cancel).to_have_class("record-action outline")
            cancel.click()
            new.click()
            inputs = page.locator("#personal form")
            date = inputs.locator("input[name=date]")
            name = inputs.locator("input[name=name]")
            if width==320:
                for dimension in ("width", "height"):
                    assert date.bounding_box()[dimension] == name.bounding_box()[dimension]
                assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
            assert date.get_attribute("type")=="date"
            choose_date(page, "2026-12-06")
            name.fill("합성 대회")
            inputs.locator("input[name=course]").fill("10K")
            inputs.locator("input[name=net]").fill("00:52:10")
            large = upload("large.jpg", "JPEG", (4032,3024))
            rotated = upload("rotated.jpg", "JPEG", (4032,3024), 6)
            png = upload("large.png", "PNG", (4032,3024))
            small = upload("small.png", "PNG", (120,60))
            assert all(len(f["buffer"])<2097152 for f in (large,rotated,png,small))
            assert Image.open(BytesIO(large["buffer"])).size==(4032,3024)
            record_id = None
            for edit in (False,True):
                if edit:
                    edit_link=page.get_by_role("link",name="기록 수정",exact=True)
                    expect(edit_link).to_have_class("record-action")
                    edit_link.click()
                    for i in range(1,6):
                        page.get_by_role("button",name=f"사진 {i} 제거").click()
                cert = inputs.locator("input[name=certificate]")
                photos = inputs.locator("input[name=upload]")
                if edit:
                    # A plausible encoder response can still contain the oversized source.
                    raw_url="data:image/jpeg;base64,"+base64.b64encode(large["buffer"]).decode()
                    page.evaluate("""url=>{window.encode=HTMLCanvasElement.prototype.toDataURL;
                        HTMLCanvasElement.prototype.toDataURL=()=>url;}""",raw_url)
                    cert.set_input_files(large)
                    expect(inputs.locator("[role=status]")).to_contain_text("기록증을 확인")
                    expect(inputs.locator("[role=status]")).to_contain_text("변환된 이미지 크기")
                    expect(page.locator(".uploaded-certificate img")).to_have_attribute("src",existing_certificate)
                    page.evaluate("() => {HTMLCanvasElement.prototype.toDataURL=window.encode;}")
                    photos.set_input_files(dict(name="bad.gif",mimeType="image/gif",buffer=b"GIF89a"))
                    expect(inputs.locator("[role=status]")).to_contain_text("사진 1 (bad.gif)")
                    expect(name).to_have_value("합성 대회")
                    expect(page.locator(".uploaded-certificate img")).to_have_attribute("src",existing_certificate)
                cert.set_input_files(rotated if edit else large)
                photos.set_input_files([large,rotated,png,small,small])
                expect(page.get_by_alt_text("선택한 사진 5")).to_be_visible()
                api = "record-update" if edit else "record-save"
                if edit:
                    page.get_by_role("button",name="미리보기",exact=True).click()
                with page.expect_response(base+"api/"+api) as write:
                    page.get_by_role("button",name="변경사항 저장" if edit else "기록 등록",exact=True).click()
                response = write.value
                assert response.status == 200
                saved_id = response.json()["result"]
                if edit:
                    assert saved_id == record_id
                else:
                    record_id = saved_id
                data=response.request.post_data_json["data"]
                expected=[(3000,4000) if edit else (4000,3000),(4000,3000),(3000,4000),(4000,3000),(120,60),(120,60)]
                for encoded,size in zip([data["certificate"],*data["photos"]],expected,strict=True):
                    raw=base64.b64decode(encoded,validate=True)
                    assert len(raw)<=2097152
                    with Image.open(BytesIO(raw)) as transmitted:
                        assert transmitted.size==size
                        assert transmitted.width*transmitted.height<=12000000
                assert base64.b64decode(data["photos"][-1])==small["buffer"]
                # 261207TT003U_FIX01: 해시가 먼저 바뀌므로 같은 ID의 상세 렌더와 재조회를 확인한 뒤 새로고침한다.
                detail_url = base+"#record/"+record_id
                existing_certificate = "/record-certificate/"+record_id
                edit_link = page.get_by_role("link", name="기록 수정", exact=True)
                certificate = page.locator("#personal .uploaded-certificate img")
                for after_reload in (False, True):
                    if after_reload:
                        page.reload(wait_until="domcontentloaded")
                    expect(page).to_have_url(detail_url)
                    expect(edit_link).to_be_visible()
                    expect(edit_link).to_have_attribute("href", "#record-edit/"+record_id)
                    expect(certificate).to_be_visible()
                    expect(certificate).to_have_attribute("src", existing_certificate)
                    assert certificate.evaluate("async img => {await img.decode(); return img.naturalWidth > 0;}")
                    lookup = page.request.get(base+"api/records")
                    assert lookup.status == 200
                    saved, = lookup.json()
                    assert saved["id"] == record_id and saved["certificate"] == existing_certificate
                    assert saved["revision"] == int(edit)
                    assert saved["date"]=="2026-12-06" and len(saved["photos"])==5
            back=page.locator('#personal a[href="#records"]')
            expect(back).to_have_class("record-action outline")
            back.click()
            expect(new).to_be_visible()
            server.shutdown()
        browser.close()
