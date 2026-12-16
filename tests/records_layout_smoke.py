"""Check record layout and capture the three user-facing views in a temporary registry."""
import argparse
import os
import shutil
from http.server import ThreadingHTTPServer
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread

from playwright.sync_api import expect, sync_playwright

from tests.record_calendar_helper import choose_date, fill_record_field
from src.race_manager import Manager
from src.race_web import handler


def check_date(page, form, engine):
    date = form.locator("[name=date]")
    edition = form.locator("[name=edition]")
    if not date.is_visible():
        trigger = form.locator(".calendar-trigger")
        choose_date(page, "2026-12-06")
        trigger.click()
        page.keyboard.press("ArrowRight")
        page.keyboard.press("Enter")
        expect(date).to_have_value("2026-12-07")
        trigger.click()
        page.keyboard.press("Escape")
        expect(trigger).to_be_focused()
        return
    for value in ("", "2026-12-06"):
        date.fill(value)
        expect(date).to_have_value(value)
        a, b = date.bounding_box(), edition.bounding_box()
        assert all(abs(a[k]-b[k]) <= 1 for k in ("x", "width", "height")), (a,b)
        print("date", page.viewport_size["width"], value or "empty", a["width"], a["height"])
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        date.click()
        if value and engine=="chromium":
            page.keyboard.press("ArrowRight")
            page.keyboard.press("Enter")
            expect(date).to_have_value("2026-12-07")
            date.focus()
            page.keyboard.type("01022022")
            expect(date).to_have_value("2026-12-07")
            date.fill(value)
        else:
            page.keyboard.press("Escape")


def run(output, mobile_engine):
    with TemporaryDirectory() as tmp, sync_playwright() as pw:
        os.environ["TRITRACK_TELEMETRY_DIR"] = tmp+"/logs"
        for width, device in [(320,None), (390,"mobile"), (1280,"pc")]:
            mobile = width != 1280
            engine = mobile_engine if mobile else "chromium"
            browser = getattr(pw,engine).launch(**({"executable_path":shutil.which("chromium")} if engine=="chromium" else {}))
            options = dict(pw.devices["iPhone 13"]) if mobile else {}
            options.pop("default_browser_type",None)
            options.update(viewport={"width":width,"height":844 if mobile else 960},locale="ko-KR",reduced_motion="reduce")
            page = browser.new_page(**options)
            with ThreadingHTTPServer(("127.0.0.1",0),handler(Manager(Path(tmp)/str(width)))) as server:
                Thread(target=server.serve_forever,daemon=True).start()
                base=f"http://127.0.0.1:{server.server_port}/"
                def capture(view):
                    if device:
                        page.evaluate("document.activeElement.blur();window.scrollTo(0,0)")
                        page.evaluate("Promise.all(Array.from(document.images).map(i=>i.decode()))")
                        page.screenshot(path=output/f"FIX03-{device}-{view}.png",full_page=True)
                page.goto(base+"#record-new")
                form=page.locator("#personal form")
                check_date(page,form,engine)
                for key,value in dict(name="한강 겨울 달리기",edition="제3회",date="2026-12-06",course="10 km",bib="1206",net="00:52:10",memo="겨울 강변을 달린 합성 기록입니다.").items():
                    fill_record_field(page, key, value)
                capture("register")
                cancel=page.get_by_role("link",name="취소",exact=True)
                def appearance(control):
                    return control.evaluate("""e => ['height','borderRadius','borderTopWidth','borderColor','backgroundColor','padding','font'].map(k=>getComputedStyle(e)[k])""")
                secondary=appearance(cancel)
                form.get_by_role("button",name="기록 등록",exact=True).click()
                edit=page.get_by_role("link",name="기록 수정",exact=True)
                delete=page.get_by_role("button",name="기록 삭제",exact=True)
                expect(edit).to_be_visible()
                assert appearance(delete)==secondary
                assert edit.bounding_box()["y"]==delete.bounding_box()["y"]
                assert edit.bounding_box()["height"]==delete.bounding_box()["height"]
                edit.focus()
                page.keyboard.press("Tab")
                expect(delete).to_be_focused()
                edit.click()
                back=page.locator('#personal a[href="#records"]').first
                assert appearance(cancel)==appearance(back)==secondary
                check_date(page,form,engine)
                capture("edit")
                form.locator("[name=bib]").fill("9999")
                cancel.click()
                edit.click()
                expect(form.locator("[name=bib]")).to_have_value("1206")
                back.click()
                card=page.locator(".record-card").first
                expect(card).to_be_visible()
                buttons=page.locator(".record-list-heading nav a")
                def gap():
                    bottom=max(b["y"]+b["height"] for b in (el.bounding_box() for el in buttons.all()))
                    return card.bounding_box()["y"]-bottom
                print("list gap",width,gap())
                assert 11<=gap()<=13
                capture("list")
                # Force a second button row to exercise the final-row spacing.
                page.locator(".record-list-heading nav").evaluate("e=>e.style.width='108px'")
                assert buttons.first.bounding_box()["y"] < buttons.last.bounding_box()["y"]
                assert 11<=gap()<=13
                card.click()
                page.once("dialog",lambda dialog:dialog.dismiss())
                delete.click()
                expect(edit).to_be_visible()
                page.once("dialog",lambda dialog:dialog.accept())
                delete.click()
                expect(page.get_by_text("등록된 기록이 없습니다.",exact=True)).to_be_visible()
                server.shutdown()
            browser.close()


if __name__=="__main__":
    parser=argparse.ArgumentParser()
    parser.add_argument("output",type=Path)
    parser.add_argument("--mobile-engine",choices=["webkit","chromium"],default="webkit")
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    run(args.output,args.mobile_engine)
