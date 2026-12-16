from base64 import b64decode
from http.server import ThreadingHTTPServer
from io import BytesIO
from threading import Thread
import shutil

from PIL import Image
import pytest

from tests.record_calendar_helper import fill_record_field
from src.race_manager import Manager
from src.race_web import handler


def photo(color, mpo=False):
    first = Image.new("RGB", (240,160) if mpo else (4032,3024), color)
    out = BytesIO()
    if mpo:
        first.save(out, "MPO", save_all=True, append_images=[Image.new("RGB", first.size, "black")])
        assert Image.open(BytesIO(out.getvalue())).format=="MPO"
    else:
        first.save(out, "JPEG")
    return dict(name=color+(".mpo" if mpo else ".jpg"),mimeType="application/octet-stream" if mpo else "image/jpeg",buffer=out.getvalue())


@pytest.mark.parametrize("mpo",[False,True])
def test_three_photos(tmp_path, monkeypatch, mpo):
    pw=pytest.importorskip("playwright.sync_api")
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR",str(tmp_path/"logs"))
    with ThreadingHTTPServer(("127.0.0.1",0),handler(Manager(tmp_path/"registry"))) as server, pw.sync_playwright() as driver:
        Thread(target=server.serve_forever,daemon=True).start()
        browser=driver.chromium.launch(executable_path=shutil.which("chromium"))
        page=browser.new_page()
        base=f"http://127.0.0.1:{server.server_port}/"
        page.goto(base+"#record-new")
        form=page.locator("#personal form")
        for k,v in dict(name="합성 대회",date="2026-12-06",course="10K",net="00:50:01").items():
            fill_record_field(page, k, v)
        picker=form.locator("[name=upload]")
        files=[photo("red"),photo("lime",mpo),photo("blue")]
        for pos in range(3):
            bad=files.copy()
            bad[pos]=dict(name="sample.dng",mimeType="image/dng",buffer=b"II*\x00synthetic") if mpo else dict(name="broken.jpg",mimeType="image/jpeg",buffer=b"\xff\xd8broken")
            picker.set_input_files(bad)
            form.get_by_role("button",name="기록 등록",exact=True).click()
            status=form.locator("[role=status]")
            pw.expect(status).to_contain_text(f"사진 {pos+1}")
            if mpo:
                pw.expect(status).to_contain_text("JPEG로 변환")
            pw.expect(form.locator("[name=name]")).to_have_value("합성 대회")
            assert page.request.get(base+"api/records").json()==[]
        picker.set_input_files(files)
        pw.expect(page.get_by_alt_text("선택한 사진 3")).to_be_visible()
        with page.expect_response(base+"api/record-save") as save:
            form.get_by_role("button",name="기록 등록",exact=True).click()
        assert save.value.status==200
        sent=save.value.request.post_data_json["data"]["photos"]
        assert len(sent)==3 and Image.open(BytesIO(b64decode(sent[1]))).format=="JPEG"
        pw.expect(page.get_by_role("link", name="기록 수정")).to_be_visible()
        page.reload()
        pw.expect(page.get_by_role("link",name="기록 수정")).to_be_visible()
        record,=page.request.get(base+"api/records").json()
        assert record["certificate"] is None and len(record["photos"])==3
        for channel,path in enumerate(record["photos"]):
            im=Image.open(BytesIO(page.request.get(base.rstrip("/")+path).body()))
            assert im.size==((240,160) if mpo and channel==1 else (4000,3000))
            assert im.getpixel((120,80))[channel]>245
        browser.close()
        server.shutdown()


def test_server_distinguishes_photo_format_and_pixel_limit():
    from base64 import b64encode
    from src.race_records import validate_record
    from tests.test_personal_records import draft, pixel

    for unsupported, reason in [(True,"미지원"), (False,"1200만")]:
        raw=photo("green",mpo=unsupported)["buffer"]
        with pytest.raises(ValueError,match=f"사진 2: .*{reason}"):
            validate_record(dict(draft(),photos=[pixel(),b64encode(raw).decode(),pixel()]))
