"""Read stored batch results through the management screen without collecting."""
from contextlib import closing
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
from threading import Thread

import pytest
from playwright.sync_api import expect, sync_playwright

from src.race_manager import Manager
from src.race_web import handler
from src.tritrack import setup


# 261209TT001U_FIX02: 저장된 관측·확정값을 그대로 읽는 목록과 상세를 모바일과 PC에서 확인한다.
@pytest.mark.parametrize("width", [390,1280])
def test_saved_results(tmp_path, width):
    manager=Manager(tmp_path/"registry")
    path=tmp_path/"batch"
    at="2026-12-09T10:00:00+09:00"
    full=dict(race="2027-05-16T09:00:00+09:00",start="2027-01-07T10:00:00+09:00",
              close="2027-02-01T18:00:00+09:00",fee=0)
    partial=dict(full,close=None,field_status={"close":"미공개"})
    cases=[
        ("두 항목 누락","확인 필요","공식 자료 확인 필요",{"공통":dict(full,race=None)}),
        ("전체 확인","성공","",{"하프":full}),
        ("서울하프","확인 필요","접수 공지 확인 필요",{"하프":partial}),
        ("대구","확인 필요","접수 연도 미확인",{"하프":dict(full,start=None,close=None)}),
        ("고양","확인 필요","공식 접수처 과거 회차·접수일 미공개",{"하프":dict(full,start=None,close=None)}),
        ("시스템 오류","실패","secret-private-diagnostic",{}),
        ("출처 충돌","확인 필요","근거 불일치: 제공처",{}),
        ("미실행",None,None,{}),
        ("조회 중","확인 필요","인스타그램 조회 진행 중",{}),
        ("기타 검토","확인 필요","secret-private-diagnostic",{}),
        ("날짜 오류","확인 필요","하프 접수 마감일 날짜 순서 오류",{"하프":partial}),
        ("마감 누락","확인 필요","하프 접수 마감일 자료 누락",{"하프":partial}),
    ]
    with closing(sqlite3.connect(path)) as db, db:
        setup(db,"production",[])
        for i,(name,status,reason,rows) in enumerate(cases,1):
            g,n=f"https://fixture.example/{i}/guide",f"https://fixture.example/{i}/notice"
            key=manager.save(name,g,n,True)
            db.execute("INSERT INTO targets VALUES(?,?,?,?,?,?,?,?,?)",(key,name,1,g,n,status,at,reason,json.dumps(rows)))
            db.execute("INSERT INTO editions VALUES(?,?,?)",(key,1,json.dumps({"하프":full})))
    before=path.read_bytes()
    with ThreadingHTTPServer(("127.0.0.1",0),handler(manager,path)) as server:
        thread=Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            with sync_playwright() as pw:
                browser=pw.chromium.launch()
                page=browser.new_page(viewport={"width":width,"height":900})
                page.goto(f"http://127.0.0.1:{server.server_port}/#manage")
                rows=page.locator("#rows tr")
                expect(rows).to_have_count(len(cases))
                first=rows.nth(0)
                expect(first.locator("td").nth(1).locator(".list-missing small")).to_have_text(["대회일자 미확인","코스 미확인"])
                for line in first.locator(".list-missing small").all():
                    expect(line).to_be_visible()
                expect(first).not_to_contain_text("최근 수집 확인 필요")
                expect(first).to_contain_text("배치 대상")
                first.get_by_role("checkbox").check()
                expect(first.get_by_role("checkbox")).to_be_checked()
                expect(rows.nth(2).locator(".list-missing small")).to_have_text(["접수기간 미확인"])
                for i in (1,5,6,7,8,9,10):
                    expect(rows.nth(i).locator(".list-missing")).to_have_count(0)
                capture=os.environ.get("TRITRACK_FIX02_CAPTURE_DIR")
                if capture:
                    page.locator(".registry").screenshot(path=str(Path(capture)/f"FIX02-list-{width}.png"))
                detail=page.locator("#details")
                for i,reason in [(0,"대회일자 미확인"),(2,"접수 공지 확인 필요"),(3,"접수기간 미확인 · 연도 미확인"),
                                 (4,"공식 접수처에 과거 회차만 표시 · 접수일 미공개"),(5,"수집 실패"),
                                 (6,"근거 불일치"),(7,"미수집"),(8,"조회 진행 중"),(9,"공식 자료 확인 필요"),
                                 (10,"하프 접수 마감일 날짜 순서 오류"),(11,"하프 접수 마감일 미확인")]:
                    rows.nth(i).get_by_role("link",name=cases[i][0],exact=True).click()
                    results=detail.locator(".detail-results")
                    expect(results).to_contain_text(reason)
                    expect(results).not_to_contain_text("secret-private-diagnostic")
                    expect(results.locator("p").first).not_to_contain_text("확인 필요 · 접수")
                    if i==2:
                        expect(results).to_contain_text("하프 접수 마감일 미확인")
                        expect(results).to_contain_text("2027-01-07")
                        expect(results.locator("p").first).to_contain_text("2026-12-09")
                        for summary in results.locator("summary").all():
                            summary.click()
                            assert not summary.evaluate("e=>e.parentElement.open")
                        if capture:
                            detail.screenshot(path=str(Path(capture)/f"FIX02-detail-{width}.png"))
                        for summary in results.locator("summary").all():
                            summary.click()
                            assert summary.evaluate("e=>e.parentElement.open")
                browser.close()
        finally:
            server.shutdown();thread.join()
    assert path.read_bytes()==before
