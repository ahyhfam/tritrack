"""Run with python -m tests.records_browser_smoke OUTPUT_DIRECTORY."""
from contextlib import closing
from datetime import datetime
from http.server import ThreadingHTTPServer
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest.mock import patch

from PIL import Image, ImageDraw
from playwright.sync_api import expect, sync_playwright

from src.cherry_source import KST
from tests.record_calendar_helper import fill_record_field
from src.race_manager import Manager
from src.race_web import handler
from src.tritrack import setup


def run(directory, output):
    os.environ["TRITRACK_TELEMETRY_DIR"] = str(directory/"logs")
    manager = Manager(directory/"registry")
    name, guide, notice = "강변 테스트런", "https://example.org/guide", "https://example.org/notice"
    with patch("src.race_manager.resolve_public"):
        key = manager.save(name,guide,notice,True)
    month = datetime.now(KST).strftime("%Y-%m")
    start = datetime.now(KST).replace(day=1)
    from datetime import timedelta
    rows = {}
    for course in ("5K","10K"):
        row = dict(course=course,race=month+"-21T09:00:00+09:00",start=(start-timedelta(days=2)).strftime("%Y-%m-%d")+"T00:00:00+09:00",close=month+"-20T18:00:00+09:00",fee=20000)
        if course=="5K":
            row["capacity"]=500
        row["evidence"]={k:dict(url=guide,at=month+"-01T00:00:00+09:00") for k in row}
        rows[course]=row
    batch=directory/"fixture"
    with closing(sqlite3.connect(batch)) as db, db:
        setup(db,"production",[(key,name,1,guide,notice)])
        db.execute("INSERT INTO editions VALUES(?,?,?)",(key,1,json.dumps(rows)))
    with patch("src.race_manager.resolve_public"):
        manager.save("일정 미확정 테스트런","https://example.org/other","https://example.org/news",True)
    with ThreadingHTTPServer(("127.0.0.1",0),handler(manager,batch,certificate_urls=[guide])) as server, sync_playwright() as playwright:
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        browser=playwright.chromium.launch(executable_path=shutil.which("chromium"),args=["--no-sandbox"])
        page=browser.new_page(viewport=dict(width=1280,height=900),reduced_motion="reduce");errors=[]
        page.on("pageerror",lambda error:errors.append(str(error)))
        base=f"http://127.0.0.1:{server.server_port}/"
        page.goto(base+"#record-new")
        # 261207TT002C_FIX06: 실제 HTTP 요청과 격리 SQLite 행 수로 중복 등록을 확인한다.
        saves=[]; tickets=[]
        def observe(request):
            if request.url==base+"api/record-save":saves.append(request.post_data_json["key"])
            if request.url==base+"api/record-preview":tickets.append(request.method)
        page.on("request",observe)
        register=page.get_by_role("button",name="기록 등록",exact=True)
        status=page.locator("#personal form [role=status]")
        def count():
            path=directory/"registry.records.sqlite"
            if not path.exists():return 0
            with closing(sqlite3.connect(path)) as db:
                return db.execute("SELECT count(*) FROM personal_record").fetchone()[0]
        def check_editor():
            expect(register).to_be_visible()
            assert not page.get_by_role("button",name="미리보기",exact=False).count()
            assert not page.get_by_role("button",name="수정",exact=True).count()
        check_editor()
        # 261207TT002C_FIX01: 시안 C의 제목 아이콘과 미리보기 공통 템플릿을 확인한다.
        icon=page.get_by_role("heading",name="대회기록 등록").locator("img")
        icon.evaluate("e=>e.decode()")
        assert icon.get_attribute("src")=="/approved-002c/icon-record-entry.png"
        assert icon.get_attribute("alt")==""
        # 261207TT002C_FIX02: 승인된 빈 기록증과 직접 입력의 데스크톱·모바일 배치를 검증한다.
        output.mkdir(parents=True,exist_ok=True)
        empty=page.locator(".empty-certificate")
        empty.wait_for()
        # 261207TT002C_FIX03: PC 장식의 순서와 무입력 상태를 확인한다.
        blank_photo=page.locator(".preview-placeholder.empty-photo")
        blank_memo=page.locator(".preview-placeholder.race-memo")
        assert not blank_photo.count() and blank_memo.is_visible()
        assert blank_memo.bounding_box()["y"] > empty.bounding_box()["y"]
        assert blank_memo.inner_text()==""
        assert empty.inner_text()==""
        assert empty.bounding_box()["x"] >= page.locator("#personal form").bounding_box()["width"]
        assert not page.locator(".record-input-modes,.record-import,#personal [name=url]").count()
        assert not page.get_by_label("등록 대회 선택").count()
        assert page.get_by_label("레이스 메모").get_attribute("rows")=="4"
        empty.locator("img").evaluate("e=>e.decode()")
        page.screenshot(path=str(output/"registration-empty-1280.png"),full_page=True)
        for key,value in dict(name=name,net="00:29:18",memo="합성 메모").items():
            page.locator(f'#personal [name="{key}"]').fill(value)
        register.click()
        expect(status).to_contain_text("대회일")
        expect(page.locator(".calendar-trigger")).to_be_focused()
        assert not tickets and not saves and count()==0
        for key,value in dict(name=name,date=month+"-21",course="5K",net="00:29:18",bib="TEST-01",memo="합성 메모입니다.\n두 번째 줄입니다.").items():
            fill_record_field(page, key, value)
        # 261207TT002C_FIX04: 동일한 영역에서 업로드·교체·제거와 기본 기록 복귀를 확인한다.
        cert_input=page.locator("input[name=certificate]")
        cert_img=page.locator(".uploaded-certificate img")
        assert page.get_by_label("대표 사진",exact=True).count()==0
        def sample(width,height):
            canvas=Image.new("RGB",(width,height),"#f4f0e8")
            draw=ImageDraw.Draw(canvas)
            draw.rectangle((10,10,width-11,height-11),outline="#74658a",width=3)
            draw.text((35,32),"TRITRACK  /  FIXTURE",fill="#564565",font_size=18)
            draw.text((35,83),"FINISH CERTIFICATE",fill="#352944",font_size=32)
            draw.text((35,150),"TEST RUN    |    5K    |    00:25:01",fill="#584865",font_size=18)
            out=BytesIO();canvas.save(out,"PNG")
            return dict(name="sample.png",mimeType="image/png",buffer=out.getvalue())
        page.locator(".record-certificate .net-time strong").get_by_text("00:29:18").wait_for()
        page.screenshot(path=str(output/"FIX04-before-1280.png"),full_page=True)
        for width,height in [(540,220),(600,260)]:
            cert_input.set_input_files(sample(width,height))
            expect(cert_img).to_have_js_property("naturalWidth",width)
            bounds=cert_img.bounding_box()
            assert abs(bounds["width"]/bounds["height"]-width/height)<.02
        page.screenshot(path=str(output/"FIX04-upload-1280.png"),full_page=True)
        page.get_by_role("button",name="기록증 제거").click()
        assert not cert_img.count()
        assert page.locator(".record-certificate .net-time strong").inner_text()=="00:29:18"
        memo_input=page.get_by_label("레이스 메모")
        memo_value=memo_input.input_value()
        memo_input.fill("")
        assert blank_memo.is_visible()
        memo_input.fill(memo_value)
        photo=BytesIO()
        Image.new("RGB",(480,240),"#a9c5d2").save(photo,"PNG")
        page.locator('input[name=upload]').set_input_files([dict(name=f"fixture-{i}.png",mimeType="image/png",buffer=photo.getvalue()) for i in range(5)])
        assert page.locator(".record-certificate + .race-memo p").inner_text()==memo_value
        assert not page.locator("#personal .thumb,#personal .record-hero").count()
        page.screenshot(path=str(output/"FIX06-PC.png"),full_page=True)
        register.evaluate("b=>{b.click();b.click()}");page.wait_for_url("**/#record/*")
        assert len(tickets)==len(saves)==count()==1
        page.reload()
        expect(page.locator(".thumb")).to_have_count(5)
        expect(page.locator(".race-memo p")).to_have_text(memo_value)
        detail=page.url
        app=page.request.post(base+"api/application",data=dict(id=1,edition=1,guide=guide,notice=notice,applied=True))
        assert app.ok
        for width in [1280,768,375]:
            page.set_viewport_size(dict(width=width,height=900))
            for route,title,filename in [(base+"#dashboard","월별 대회 캘린더","dashboard"),(detail,"대회 기록증","detail")]:
                if filename=="dashboard":
                    page.locator(".masthead .brand").click()
                else:
                    page.locator(".recent-track .record-card").first.click()
                page.wait_for_url(route)
                page.get_by_role("heading",name=title,exact=True).wait_for()
                assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
                hero = page.locator(".masthead .hero-art")
                hero.evaluate("img=>img.decode()")
                assert hero.evaluate("img=>img.naturalWidth===690 && Math.abs(img.width/img.height-690/119)<.15")
                mark=page.locator(".brand-mark")
                assert mark.evaluate("e=>e.decode().then(()=>e.naturalWidth)")==196
                ratio=mark.evaluate("e=>e.getBoundingClientRect().width/e.closest('.masthead-inner').getBoundingClientRect().width")
                assert (.30 <= ratio <= .38) if width==375 else (.15 <= ratio <= .19)
                if filename=="dashboard":
                    assert page.get_by_text("500명",exact=False).count()
                    assert "미공개" in page.locator("#personal").inner_text()
                    assert page.locator("progress").count()==1
                    assert page.locator('[data-artwork="shoe"]').evaluate('e => getComputedStyle(e, "::after").backgroundImage.includes("registration-shoe.png")')
                    expect(page.locator("#personal [data-title-asset]")).to_have_text([
                        "월별 대회 캘린더", "코스별 모집 정원", "접수 현황", "최근 대회기록",
                    ])
                    expect(page.locator("#personal")).not_to_contain_text("장비 가격")
                    expect(page.locator("#personal")).not_to_contain_text("준비 중")
                    expect(page.locator(".race-day").first).to_have_attribute("href",guide)
                    expect(page.locator(".window").first).to_have_attribute("href",guide)
                    assert page.get_by_role("heading",name="내가 신청한 대회").locator("xpath=following-sibling::div[1]").get_by_text(name).count()
                    page.get_by_role("button",name="이전 달").click()
                    page.locator(".window").first.wait_for()
                    assert not page.locator("progress").count()
                    page.get_by_role("button",name="다음 달").click()
                    page.locator("progress").wait_for()
                else:
                    assert "건타임" not in page.locator("#personal").inner_text()
                    page.locator(".record-hero").wait_for()
                    assert page.locator(".record-certificate .certificate-emblem").evaluate("e=>e.decode().then(()=>e.naturalWidth)")==125
                    assert page.locator(".record-certificate").evaluate('e=>getComputedStyle(e,"::before").backgroundImage.includes("certificate-ribbon-top.png")')
                    assert page.locator(".race-memo h2").evaluate('e => getComputedStyle(e, "::before").backgroundImage.includes("memo-pin-left.png")')
                page.screenshot(path=str(output/f"{filename}-{width}.png"),full_page=True)
        page.goto(base+"#record-new")
        page.get_by_role("heading",name="대회기록 등록").locator("img").evaluate("e=>e.decode()")
        check_editor()
        assert empty.is_visible() and blank_memo.is_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=str(output/"registration-form-375.png"),full_page=True)
        for key,value in dict(name="합성 기록표",date=month+"-21",course="5K",net="00:25:01",bib="T001").items():
            fill_record_field(page, key, value)
        memo300="가"*99+"\n"+"ab"
        upload=page.locator("#personal input[name=upload]")
        files=[dict(name=f"shape-{i}.png",mimeType="image/png",buffer=photo.getvalue()) for i in range(6)]
        upload.set_input_files(files)
        register.click();page.get_by_role("status").filter(has_text="최대 5장").wait_for()
        upload.set_input_files(files[:5])
        cert_input.set_input_files(dict(name="broken.png",mimeType="image/png",buffer=b"synthetic invalid image"))
        expect(status).to_contain_text("기록증을 확인")
        register.click()
        expect(cert_input).to_be_focused()
        assert cert_input.evaluate("e=>e.files.length")==1 and upload.evaluate("e=>e.files.length")==5
        assert count()==1
        cert_input.set_input_files(sample(600,260))
        cert_img.wait_for()
        page.get_by_label("레이스 메모").fill(memo300+"a")
        register.click();page.get_by_role("status").filter(has_text="300바이트").wait_for()
        page.get_by_label("레이스 메모").fill(memo300)
        assert cert_img.is_visible() and page.locator(".uploaded-certificate + .race-memo p").inner_text()==memo300
        page.screenshot(path=str(output/"FIX06-mobile.png"),full_page=True)
        register.click();page.wait_for_url("**/#record/*")
        assert len(tickets)==len(saves)==count()==2
        page.reload();cert_img.wait_for()
        private_path=cert_img.get_attribute("src")
        assert private_path.startswith("/record-certificate/")
        assert page.request.get(base.rstrip("/")+private_path,headers={"Host":"untrusted.invalid"}).status==403
        assert cert_img.evaluate("e=>e.decode().then(()=>e.naturalWidth)")==600
        assert page.locator(".race-memo p").inner_text()==memo300
        assert page.locator(".thumb").count()==5
        for route in ("#records","#dashboard"):
            page.goto(base+route)
            page.locator(".record-card .uploaded-certificate img").wait_for()
            assert page.locator(".record-card .uploaded-certificate img").get_attribute("src")==private_path
            assert page.locator(".record-card .record-certificate").count()==1
            assert not page.locator('.record-card img[src^="/record-photo/"]').count()
            assert page.evaluate("document.documentElement.scrollWidth<=innerWidth")
        # 261207TT002C_FIX02: 이전 가져오기 API와 연결된 기록의 원본 링크도 계속 조회할 수 있다.
        result_table="<table><tr><th>배번호</th><th>넷타임</th></tr><tr><td>T001</td><td>00:25:01</td></tr></table>"
        with patch("src.race_certificate.PublicReader",return_value=lambda url:result_table):
            imported=page.request.post(base+"api/record-import",data={"url":guide,"bib":"T001"}).json()["result"]
        legacy=dict(imported,target=1,edition="1",name=name,date=month+"-21",course="5K")
        ticket=page.request.post(base+"api/record-preview",data=legacy).json()["result"]
        saved=page.request.post(base+"api/record-save",data=dict(data=legacy,key=ticket["key"],ticket=ticket["ticket"])).json()["result"]
        linked=next(r for r in page.request.get(base+"api/records").json() if r["id"]==saved)
        assert linked["target"]==1 and linked["url"]==guide
        page.goto(base+"#record/"+saved)
        original=page.get_by_role("link",name="원본 보기")
        original.wait_for()
        assert original.get_attribute("href")==guide
        # 261207TT002C_FIX06: 저장 거절과 커밋된 응답 유실을 별도로 재현한다.
        page.goto(base+"#record-new")
        for field,value in dict(name=name,date=month+"-21",course="5K",net="00:29:18").items():
            fill_record_field(page, field, value)
        initial=count()
        page.route("**/api/record-save",lambda route:route.fulfill(status=503,json={"error":"합성 저장 오류"}))
        register.click();expect(status).to_contain_text("합성 저장 오류")
        before_retry=len(tickets)
        register.click();expect(status).to_contain_text("합성 저장 오류")
        assert saves[-2]==saves[-1] and len(tickets)==before_retry and count()==initial
        rejected_key=saves[-1]
        page.unroute("**/api/record-save")
        page.get_by_label("레이스 메모").fill("수정한 입력")
        def lose_response(route):
            response=route.fetch()
            assert response.ok
            route.abort("failed")
        page.route("**/api/record-save",lose_response)
        register.click();expect(status).to_contain_text("다시 등록")
        assert len(tickets)==before_retry+1 and saves[-1]!=rejected_key and count()==initial+1
        page.unroute("**/api/record-save")
        register.click();page.wait_for_url("**/#record/*")
        assert saves[-1]==saves[-2] and len(tickets)==before_retry+1 and count()==initial+1
        page.reload();expect(page.locator(".race-memo p")).to_have_text("수정한 입력")
        page.goto(base+"#manage");page.get_by_role("heading",name="대회 관리",exact=True).wait_for()
        browser.close();server.shutdown()
        assert not errors, errors


if __name__=="__main__":
    with TemporaryDirectory() as temporary:
        run(Path(temporary),Path(sys.argv[1]))
