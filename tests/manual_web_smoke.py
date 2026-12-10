"""Run with python -m tests.manual_web_smoke (Playwright and Chromium required)."""
from contextlib import closing
from http.server import ThreadingHTTPServer
from pathlib import Path
from shutil import which
import sqlite3
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from src.race_enrollment import migrate
from src.race_manager import Manager
from src.race_plans import SOURCES
from src.race_web import handler
from src.tritrack import batch, setup
from src.tritrack_public import public_snapshot


from unittest.mock import patch


@patch("src.race_manager.resolve_public", lambda url: None)
def main():
    with TemporaryDirectory() as temp, sync_playwright() as automation:
        root=Path(temp)
        manager=Manager(root/"web.sqlite")
        batch_path=root/"batch.sqlite"
        (root/"batch.sqlite.lock").touch()
        registered=list(SOURCES.items())
        targets=[(manager.save(n,*p,True),n,1,*p) for n,p in registered[:-1]]
        with closing(sqlite3.connect(batch_path)) as db:
            setup(db,"production",targets)
            batch(db,False)
            with db:
                db.execute("DELETE FROM editions WHERE target=1")
        migrate(manager.path,batch_path)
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
                new_name,(guide,notice)=registered[-1]
                for field,value in (("name",new_name),("guide",guide),("notice",notice)):
                    page.locator(f"#editor input[name={field}]").fill(value)
                profile=page.locator("#editor input[name=instagram]")
                profile.fill("https://instagram.com/p/abc")
                page.locator("#save").click()
                expect(page.locator("#message")).to_contain_text("프로필 주소")
                profile.fill("https://instagram.com/race_official/?igsh=fixture")
                page.locator("[name=sport]").select_option("마라톤")
                page.locator("#save").click()
                new_pick=page.get_by_role("checkbox",name=new_name+" 선택")
                expect(new_pick).to_be_enabled()
                expect(page.locator("#rows")).to_contain_text("예약 배치 대상")
                page.get_by_role("link",name=new_name,exact=True).click()
                expect(page.locator("#details")).to_contain_text("예약 배치 대상")
                expect(page.locator("#details")).to_contain_text("수동 검증 지원")
                expect(page.get_by_role("link",name="공식 인스타그램")).to_have_attribute("href","https://www.instagram.com/race_official")
                expect(profile).to_have_value("https://www.instagram.com/race_official")
                new_pick.check()
                page.locator("#refresh").click()
                expect(page.locator("#observations")).to_contain_text("기존값 없음")
                page.locator("#cancelPreview").click()
                page.get_by_role("button",name="트레일 러닝",exact=True).click()
                expect(new_pick).to_have_count(0)
                expect(page.locator("#refresh")).to_be_disabled()
                page.get_by_role("button",name="마라톤",exact=True).click()
                expect(new_pick).not_to_be_checked()
                expect(page.locator("#rows tr")).to_have_count(1)
                page.get_by_role("button",name="전체",exact=True).click()
                assert page.locator("#filter button").all_text_contents() == [
                    "전체","마라톤","트라이애슬론","수영","트레일 러닝","기타"]

                for width in (1280,768,375):
                    page.set_viewport_size(dict(width=width,height=800))
                    expect(page.locator("#rows tr")).to_have_count(5)
                    expect(page.locator("footer")).to_contain_text("© TriTrack")
                    expect(page.get_by_role("button",name="전체",exact=True)).to_have_attribute("aria-pressed","true")
                    # 261206TT009U_FIX02: 너비별 승인 원본과 이미지 비율 및 헤더 링크를 검사한다.
                    hero=page.locator(".masthead .hero-art")
                    endpoint="/approved-002c/hero-hangang.png"
                    expect(hero).to_have_js_property("complete",True)
                    assert hero.evaluate("e=>new URL(e.currentSrc).pathname")==endpoint
                    assert hero.evaluate("e=>e.naturalWidth>0 && Math.abs(e.width/e.height-e.naturalWidth/e.naturalHeight)<.09")
                    expect(page.locator(".masthead .brand")).to_have_attribute("href","#dashboard")
                    if width == 375:
                        assert page.locator("#filter button").evaluate_all("chips=>new Set(chips.map(c=>c.offsetTop)).size") == 2
                    page.locator("#filter button").first.focus()
                    page.keyboard.press("Tab")
                    focused=page.locator(":focus")
                    assert focused.evaluate("e=>getComputedStyle(e).outlineStyle")== "solid"
                    for locator in (".badge", ".enrollment", "#save"):
                        ratio=page.locator(locator).first.evaluate(r"""e => {
                            const luminance = color => color.match(/\d+/g).slice(0,3)
                                .map(v => v/255).map(v => v <= .04045 ? v/12.92 : ((v+.055)/1.055)**2.4)
                                .reduce((sum,n,i) => sum + n*[.2126,.7152,.0722][i], 0);
                            const style=getComputedStyle(e);
                            const a=luminance(style.color), b=luminance(style.backgroundColor);
                            return (Math.max(a,b)+.05)/(Math.min(a,b)+.05);
                        }""")
                        assert ratio >= 4.5, (locator,ratio)
                    if width <= 768:
                        assert page.locator("#rows input").first.bounding_box()["width"] == 22
                        box=page.locator("#rows .pick-area").first.bounding_box()
                        assert box["width"] >= 44 and box["height"] >= 44
                    assert page.locator(".registry thead").is_visible() == (width > 800)
                    for name in SOURCES:
                        page.get_by_role("link",name=name,exact=True).click()
                        expect(page.locator("#details h2")).to_have_text(name)
                        if name == "고양특례시하프마라톤":
                            expect(page.locator("#details")).to_contain_text("지난 대회 · 새 회차 미확인")
                            expect(page.locator("#details")).to_contain_text("2026")
                        if name!=new_name:
                            expect(page.locator("#details table").first).to_be_visible()
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                    picks=page.locator("#rows input")
                    if picks.first.is_checked():
                        picks.first.uncheck()
                    picks.first.check()
                    expect(page.locator("#formTitle")).to_have_text("대회 등록")
                    expect(page.locator("#details")).to_be_empty()
                    page.get_by_role("link",name=next(iter(SOURCES)),exact=True).click()
                    field=page.locator("input[name=name]")
                    field.fill("임시 수정")
                    page.once("dialog",lambda d:d.dismiss())
                    picks.nth(1).click()
                    expect(field).to_have_value("임시 수정")
                    expect(picks.first).to_be_checked()
                    expect(picks.nth(1)).not_to_be_checked()
                    page.once("dialog",lambda d:d.accept())
                    picks.nth(1).check()
                    expect(field).to_have_value("")
                    expect(picks.first).to_be_checked()
                    page.get_by_role("link",name=next(iter(SOURCES)),exact=True).click()
                    picks.nth(1).uncheck()
                    expect(page.locator("#details")).to_be_empty()
                    expect(picks.first).to_be_checked()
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
                expect(page.get_by_role("heading",name="종목별 마지막 확정값")).to_be_visible()
                page.locator("#reset").click()
                fields=page.locator("#editor input:not([type=checkbox])")
                for i,value in enumerate(("새 대회","https://example.invalid/g","https://example.invalid/n")):
                    fields.nth(i).fill(value)
                page.locator("#save").click()
                expect(fields.first).to_have_value("")
                page.get_by_role("link",name="새 대회",exact=True).click()
                expect(page.locator("#details")).to_contain_text("예약 배치 대상")
                expect(page.locator("#details")).to_contain_text("미수집")
                from .test_race_enrollment import GUIDE_TEXT, NOTICE_TEXT
                from src.race_enrollment import eligible
                pages = {"https://example.invalid/g": GUIDE_TEXT.replace("합성 대회","새 대회"),
                         "https://example.invalid/n": NOTICE_TEXT.replace("합성 대회","새 대회")}
                with closing(sqlite3.connect(batch_path)) as db:
                    batch(db,False,targets=eligible(manager.path,db),reader=pages.__getitem__)
                page.reload()
                target_row = page.locator("#rows tr").filter(has=page.get_by_role("link",name="새 대회",exact=True))
                expect(target_row).to_contain_text("최근 수집 성공")
                page.get_by_role("link",name="새 대회",exact=True).click()
                expect(page.locator("#details")).to_contain_text("30,000")
                fields.first.fill("수정한 대회")
                page.locator("#save").click()
                expect(page.get_by_role("link",name="수정한 대회")).to_be_visible()
                expect(fields.first).to_have_value("수정한 대회")
                fields.first.fill(next(iter(SOURCES)))
                page.locator("#save").click()
                expect(page.locator("#message")).to_contain_text("이미 등록")
                expect(fields.first).to_have_value(next(iter(SOURCES)))
                page.once("dialog",lambda d:d.dismiss())
                page.locator("#remove").click()
                expect(page.get_by_role("link",name="수정한 대회")).to_be_visible()
                page.once("dialog",lambda d:d.accept())
                page.locator("#remove").click()
                expect(page.get_by_role("link",name="수정한 대회")).to_have_count(0)
                assert not errors, errors
                browser.close()
            finally:
                server.shutdown()
                thread.join()
    print("Chromium 1280px / 768px / 375px · 목록, 5개 상세, 선택 조회·취소, Dashboard, 등록·수정·실패 통과")


if __name__ == "__main__":
    main()
