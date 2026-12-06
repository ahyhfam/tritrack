"""Run with python -m tests.manual_web_smoke (Playwright and Chromium required)."""
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path
from shutil import which
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from src.race_manager import Manager
from src.race_plans import SOURCES
from src.race_web import handler
from src.tritrack import batch, setup
from src.tritrack_public import public_snapshot


def main():
    with TemporaryDirectory() as temp, sync_playwright() as automation:
        root=Path(temp)
        manager=Manager(root/"web.sqlite")
        batch_path=root/"batch.sqlite"
        targets=[(manager.save(n,*p,True),n,1,*p) for n,p in SOURCES.items()]
        with closing(sqlite3.connect(batch_path)) as db:
            setup(db,"production",targets)
            batch(db,False)
            with db:
                db.execute("DELETE FROM editions WHERE target=1")
        def collect(name,live):
            return public_snapshot(name,False)
        with ThreadingHTTPServer(("127.0.0.1",0),handler(manager,batch_path,collect)) as server:
            thread=Thread(target=server.serve_forever)
            thread.start()
            try:
                browser=automation.chromium.launch(executable_path=which("chromium"))
                page=browser.new_page()
                errors=[]
                page.on("pageerror",lambda error: errors.append(str(error)))
                page.goto(f"http://127.0.0.1:{server.server_port}")
                for width in (1280,375):
                    page.set_viewport_size(dict(width=width,height=800))
                    expect(page.locator("#rows tr")).to_have_count(5)
                    for name in SOURCES:
                        page.get_by_role("link",name=name,exact=True).click()
                        expect(page.locator("#details h2")).to_have_text(name)
                        expect(page.locator("#details table").first).to_be_visible()
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    page.locator("#rows input").first.check()
                    page.locator("#refresh").click()
                    expect(page.locator("#observations article").first).to_be_visible()
                    page.locator("#cancelPreview").click()
                    page.get_by_role("link",name="TriTrack").click()
                    expect(page.locator("#placeholder h1")).to_have_text("Dashboard")
                    page.get_by_role("link",name="대회 관리",exact=True).click()
                page.locator("#refresh").click()
                page.locator("#confirmPreview").click()
                expect(page.locator("#message")).to_contain_text("1개 대회 수동 확인 저장")
                page.get_by_role("link",name=next(iter(SOURCES)),exact=True).click()
                expect(page.get_by_role("heading",name="수동 확인 · 마지막 확정값")).to_be_visible()
                page.locator("#reset").click()
                fields=page.locator("#editor input:not([type=checkbox])")
                for i,value in enumerate(("새 대회","https://example.invalid/g","https://example.invalid/n")):
                    fields.nth(i).fill(value)
                page.locator("#save").click()
                expect(fields.first).to_have_value("")
                page.get_by_role("link",name="새 대회",exact=True).click()
                fields.first.fill("수정한 대회")
                page.locator("#save").click()
                expect(page.get_by_role("link",name="수정한 대회")).to_be_visible()
                expect(fields.first).to_have_value("수정한 대회")
                fields.first.fill(next(iter(SOURCES)))
                page.locator("#save").click()
                expect(page.locator("#message")).to_contain_text("이미 등록")
                expect(fields.first).to_have_value(next(iter(SOURCES)))
                assert not errors, errors
                browser.close()
            finally:
                server.shutdown()
                thread.join()
    print("Chromium 1280px / 375px · 목록, 5개 상세, 선택 조회·취소, Dashboard, 등록·수정·실패 통과")


if __name__ == "__main__":
    main()
