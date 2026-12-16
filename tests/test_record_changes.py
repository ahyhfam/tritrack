"""Synthetic, transactional and browser checks for saved personal records."""
from contextlib import closing
from http.server import ThreadingHTTPServer
from io import BytesIO
import re
import shutil
import sqlite3
import subprocess
from threading import Thread

from PIL import Image, ImageDraw, ImageFont
import pytest

from tests.record_calendar_helper import fill_record_field
from src.race_manager import Manager
from src.race_records import Records, RecordConflict
from src.race_web import handler
from tests.test_personal_records import draft, pixel


def test_atomic_changes(tmp_path, monkeypatch):
    records = Records(Manager(tmp_path/"registry"))
    monkeypatch.setattr("src.race_manager.resolve_public", lambda url: None)
    target = records.manager.save("합성 대회", "https://example.org/guide", "https://example.org/notice", True)
    targets = records.manager.view()
    data = dict(draft(), target=target, photos=[pixel()], certificate=pixel())
    submission = dict(records.preview(data), data=data)
    key = records.save(submission)
    other = records.save(dict(records.preview(data), data=data))
    application = dict(id=target, edition=1, guide="guide", notice="notice", applied=True)
    records.application(application)
    old_photo, old_cert = records.photo(key, 0), records.certificate(key)
    change = dict(id=key, revision=0, keepPhotos=[0], data=dict(draft(), target=9))
    with pytest.raises(ValueError):
        records.change(dict(change, keepPhotos=[4]))
    assert records.change(change) == key
    with pytest.raises(RecordConflict):
        records.change(change)
    assert records.photo(key, 0) == old_photo and records.certificate(key) == old_cert
    assert next(r for r in records.list() if r["id"] == key)["target"] == target
    with closing(records.connect()) as db, db:
        db.execute("""CREATE TRIGGER fail_delete BEFORE DELETE ON personal_record
                      BEGIN SELECT RAISE(ABORT,'synthetic failure'); END""")
    with pytest.raises(sqlite3.IntegrityError):
        records.change(dict(id=key, revision=1), delete=True)
    assert records.photo(key, 0) == old_photo and records.certificate(key) == old_cert
    with closing(records.connect()) as db, db:
        db.execute("DROP TRIGGER fail_delete")
    records.change(dict(id=key, revision=1), delete=True)
    with pytest.raises(RecordConflict):
        records.save(submission)
    assert records.photo(key, 0) is None and records.certificate(key) is None
    assert records.list()[0]["id"] == other and records.photo(other, 0) == old_photo
    assert records.manager.view() == targets
    assert records.applied() == {(target, 1, "guide", "notice")}


def fixture_image():
    # Place small print and a marker on white paper, then rotate the sensor pixels.
    img = Image.new("RGB", (3000, 4100), "white")
    pen = ImageDraw.Draw(img)
    pen.rectangle((0, 0, 200, 200), fill="red")
    pen.text((250, 250), "FINISH 00:52:10", font=ImageFont.load_default(size=32), fill="black")
    exif = Image.Exif()
    exif[274], exif[315] = 6, "synthetic"
    output = BytesIO()
    img.transpose(Image.Transpose.ROTATE_90).save(output, "JPEG", exif=exif)
    return dict(name="finish.jpg", mimeType="image/jpeg", buffer=output.getvalue())


@pytest.mark.parametrize("width", [1280, 375])
def test_record_lifecycle(tmp_path, monkeypatch, width):
    playwright = pytest.importorskip("playwright.sync_api")
    expect = playwright.expect
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path/"logs"))
    manager = Manager(tmp_path/"registry")
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(manager, None)) as server, playwright.sync_playwright() as pw:
        Thread(target=server.serve_forever, daemon=True).start()
        base = f"http://127.0.0.1:{server.server_port}/"
        browser = pw.chromium.launch(executable_path=shutil.which("chromium"), args=["--no-sandbox"])
        page = browser.new_page(viewport={"width":width, "height":900})
        page.goto(base+"#records")
        register = page.get_by_role("link", name="＋ 기록 등록")
        expect(register).to_be_visible()
        assert register.bounding_box()["height"] == (40 if width==375 else 34)
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.set_viewport_size({"width":280, "height":900})
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        page.set_viewport_size({"width":width, "height":900})
        register.click()
        for field, value in draft().items():
            fill_record_field(page, field, value)
        cert = fixture_image()
        output = BytesIO()
        Image.new("RGB", (1000, 800), "blue").save(output, "PNG", compress_level=0)
        photo = dict(name="photo.png", mimeType="image/png", buffer=output.getvalue())
        assert len(photo["buffer"]) > 2*1024*1024
        upload = page.locator("input[name=upload]")
        certificate = page.locator("input[name=certificate]")
        certificate.set_input_files(cert)
        upload.set_input_files([photo]*5)
        page.locator(".uploaded-certificate img").wait_for()
        page.get_by_role("button", name="기록 등록", exact=True).click()
        page.wait_for_url("**/#record/*")
        detail = page.url
        key = detail.split("/")[-1]
        def records():
            return page.request.get(base+"api/records").json()
        record, = records()
        assert record["id"] == key and len(record["photos"]) == 5
        def fetch(path):
            return page.request.get(base.rstrip("/")+path)
        with Image.open(BytesIO(fetch(record["certificate"]).body())) as image:
            assert image.height > image.width and image.width*image.height <= 12000000
            assert image.getpixel((30,30))[0] > 240 and image.getpixel((30,30))[1] < 20
            assert image.crop((240,240,600,290)).convert("L").getextrema()[0] < 20
            assert not image.getexif()
            if shutil.which("tesseract"):
                sample = tmp_path/"finish-time.png"
                image.crop((220,220,600,310)).save(sample)
                read = subprocess.check_output(["tesseract",str(sample),"stdout","--psm","7"], text=True)
                assert "00:52:10" in read
        before = fetch(record["photos"][0]).body()
        edit = page.get_by_role("link", name="기록 수정")
        edit.click()
        page.get_by_label("레이스 메모").fill("취소")
        page.get_by_role("link", name="취소", exact=True).click()
        expect(page.locator(".race-memo p")).to_have_text(draft()["memo"])
        edit.click()
        stale = browser.new_page()
        stale.goto(page.url)
        stale.get_by_label("레이스 메모").fill("오래된 탭")
        stale.get_by_role("button", name="미리보기").click()
        certificate.set_input_files(dict(name="bad.png", mimeType="image/png", buffer=b"bad"))
        expect(page.get_by_role("status").filter(has_text="기록증을 확인")).to_be_visible()
        expect(page.locator(".uploaded-certificate img")).to_be_visible()
        expect(page.get_by_label("레이스 메모")).to_have_value(draft()["memo"])
        page.evaluate("window.originalEncode=HTMLCanvasElement.prototype.toDataURL; HTMLCanvasElement.prototype.toDataURL=()=> 'data:,'")
        certificate.set_input_files(cert)
        expect(page.locator("form [role=status]")).to_contain_text("변환할 수 없습니다")
        expect(page.locator(".uploaded-certificate img")).to_have_attribute("src", record["certificate"])
        page.evaluate("() => { HTMLCanvasElement.prototype.toDataURL=window.originalEncode; }")
        certificate.set_input_files(cert)
        expect(page.locator(".uploaded-certificate img")).to_have_attribute("src", re.compile("^data:"))
        page.get_by_role("button", name="사진 1 제거").click()
        upload.set_input_files(photo)
        page.get_by_role("button", name="미리보기").click()
        page.get_by_role("button", name="변경사항 저장").click()
        page.wait_for_url(detail)
        stale.get_by_role("button", name="변경사항 저장").click()
        expect(stale.locator("form [role=status]")).to_contain_text("다시 불러오세요")
        record, = records()
        assert record["id"] == key and fetch(record["photos"][0]).body() == before
        edit.click()
        page.get_by_role("button", name="기록증 제거").click()
        page.get_by_role("button", name="미리보기").click()
        page.get_by_role("button", name="변경사항 저장").click()
        page.wait_for_url(detail)
        expect(page.locator(".record-certificate")).to_be_visible()
        for path in ("record-update", "record-delete"):
            assert page.request.post(base+"api/"+path, data={}, headers={"Origin":"https://untrusted.invalid"}).status == 403
        def cancel(dialog):
            assert record["name"] in dialog.message and record["date"] in dialog.message
            dialog.dismiss()
        page.once("dialog", cancel)
        remove = page.get_by_role("button", name="기록 삭제")
        remove.click()
        assert len(records()) == 1
        page.once("dialog", lambda dialog:dialog.accept())
        remove.click()
        page.wait_for_url("**/#records")
        expect(page.get_by_text("등록된 기록이 없습니다.",exact=True)).to_be_visible()
        assert all(fetch(path).status == 404 for path in [record["certificate"], *record["photos"]])
        page.goto(base+"#dashboard")
        expect(page.get_by_text("등록된 기록이 없습니다.",exact=True)).to_be_visible()
        browser.close()
        server.shutdown()
