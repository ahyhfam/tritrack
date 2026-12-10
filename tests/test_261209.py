"""Approved registration lifecycle through the management screen and scheduled CLI."""
from contextlib import closing
from http.server import ThreadingHTTPServer
import json
import os
from pathlib import Path
import sqlite3
from threading import Event, Thread

import pytest
from playwright.sync_api import expect, sync_playwright

from src.race_manager import Manager
from src.race_web import handler
from src.race_messages import render
from src.tritrack import main

NAME = "안양천 장미꽃 축제 마라톤"
PAIR = ("https://roserun.kr/info/", "https://roserun.kr/notices/")
GUIDE = (Path(__file__).resolve().parents[1] / "fixtures/rose-guide.html").read_text()


def test_management_registration(tmp_path, monkeypatch):
    web, production = tmp_path / "registry", tmp_path / "test-batch"
    manager = Manager(web)
    monkeypatch.setenv("TRITRACK_TEST_REGISTRY_DB", str(web.resolve()))
    monkeypatch.setenv("TRITRACK_TEST_BATCH_DB", str(production.resolve()))
    monkeypatch.setenv("TRITRACK_APPROVED_TEST_CHANNEL", "CTEST")
    monkeypatch.setenv("TRITRACK_APPROVED_PRODUCTION_CHANNEL", "CPROD")
    monkeypatch.setenv("TRITRACK_TEST_SLACK_BOT_TOKEN", "synthetic")
    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR", str(tmp_path / "logs"))
    args = ["--production-db", str(production), "--test-collection", "--live"]
    main(args + ["--import-targets", str(web)])
    # Production mode cannot open the isolated test database.
    with pytest.raises(SystemExit):
        main(["--live","--production-db",str(production),"--registry-db",str(web)])
    args += ["--registry-db", str(web), "--send-slack", "CTEST"]
    messages, reads = [], []
    entered, release, delivered = Event(), Event(), Event()
    html = GUIDE.replace("2027년", "2020년").replace("<dt>집결시간", "<dt>대회장소</dt><dd>안양천</dd><dt>집결시간")
    def reader(url):
        reads.append(url)
        entered.set()
        assert release.wait(15)
        return html if url == PAIR[0] else ""
    def transport(channel, event, token):
        assert (channel, token) == ("CTEST", "synthetic")
        messages.append(render(event))
        delivered.set()
        return "success"
    monkeypatch.setattr("src.public_http.PublicReader", lambda: reader)
    monkeypatch.setattr("src.tritrack_slack.slack", transport)
    with ThreadingHTTPServer(("127.0.0.1", 0), handler(manager, production)) as server:
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with sync_playwright() as engine:
                browser = engine.chromium.launch()
                page = browser.new_page(viewport={"width":390,"height":844})
                page.goto(f"http://127.0.0.1:{server.server_port}/#manage")
                for key, value in zip(("name","guide","notice"), (NAME,*PAIR)):
                    page.locator(f"#editor [name={key}]").fill(value)
                page.locator("#save").click()
                expect(page.locator("#message")).to_have_text("저장했습니다.")
                assert entered.wait(5) and not messages
                scheduled_done, scheduled_errors = Event(), []
                def simultaneous_schedule():
                    try:
                        main(args,transport=transport)
                    except BaseException as exc:
                        scheduled_errors.append(exc)
                    finally:
                        scheduled_done.set()
                lock_observed = Event()
                import fcntl
                flock = fcntl.flock
                def observe_lock(file, operation):
                    if file.name.endswith(".instant.lock") and operation & fcntl.LOCK_SH:
                        lock_observed.set()
                    return flock(file, operation)
                monkeypatch.setattr(fcntl,"flock",observe_lock)
                concurrent = Thread(target=simultaneous_schedule, daemon=True)
                concurrent.start()
                assert lock_observed.wait(5)
                release.set()
                assert scheduled_done.wait(10) and not scheduled_errors
                assert delivered.wait(10)
                assert len(messages)==1 and "대회 최초 등록" in messages[0] and "2020년" in messages[0]
                assert reads == list(PAIR)
                page.reload()
                page.get_by_role("link", name=NAME, exact=True).click()
                detail = page.locator("#details")
                expect(detail.locator(".detail-card h3")).to_have_text(["언제?","어디서?","어떤 코스?","접수는?"],use_inner_text=True)
                expect(detail.locator(".detail-card").nth(2)).to_contain_text("하프")
                expect(detail.locator(".detail-card").nth(3)).to_contain_text("2020-05-16")
                expect(detail.get_by_role("link",name="대회 요강 바로가기")).to_have_attribute("href",PAIR[0])
                expect(detail).to_contain_text("이번 관측")
                expect(detail).to_contain_text("마지막 확정값")
                result = page.evaluate("""() => {
                    const status="확인 필요", good={course:"하프",race:"2027-01-01",start:"2026-12-01",fee:0};
                    return [
                        missingFields({status,observed:[{...good,course:"공통",race:null}]}),
                        missingFields({status,observed:[{...good,course:"공통",fee:null}]}),
                        missingFields({status,observed:[good]}),
                        ...["실패","미수집","등록 정보 변경"].map(status=>missingFields({status})),
                        missingFields({status,reason:"출처 불일치",observed:[]})
                    ];
                }""")
                assert result == [["대회일자 미확인","코스 미확인"],["코스 미확인","참가비 미확인"],[],[],[],[],[]]
                for summary in detail.locator(".batch-values summary").all():
                    summary.click()
                # 261209TT001U_FIX01: 같은 관리 상세에서 반응형 배치, 공식 링크, 체크 저장과 펼침을 검증한다.
                for width in (390, 1023, 1024, 1280, 1536):
                    page.set_viewport_size({"width":width,"height":900})
                    cards = [c.bounding_box() for c in detail.locator(".detail-card").all()]
                    date, place, course, registration = cards
                    actions = detail.locator(".detail-links").bounding_box()
                    if width < 1024:
                        assert len({c["x"] for c in cards}) == 1
                        assert [c["y"] for c in cards] == sorted(c["y"] for c in cards)
                    else:
                        assert date["y"] == registration["y"] < place["y"] == course["y"]
                        assert date["x"] == place["x"] < registration["x"] == course["x"] < actions["x"]
                        expect(detail.locator(".detail-card h3")).to_have_text(["대회일","장소","코스","접수기간"],use_inner_text=True)
                        # 261209TT001U_FIX03: 전체 폭 제목 아래 좌우의 실제 시작선을 검증한다.
                        header=detail.locator(".detail-introduction").bounding_box()
                        side=detail.locator(".detail-application h3").bounding_box()
                        assert header["x"]==date["x"] and header["width"]>actions["x"]-date["x"]
                        assert header["y"]+header["height"] <= date["y"] == side["y"]
                        ratio = detail.locator(".detail-cards").bounding_box()["width"] / detail.locator(".detail-sidebar").bounding_box()["width"]
                        assert abs(ratio-2)<0.02
                    assert detail.evaluate("e=>e.scrollWidth<=e.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth")
                    # 261209TT001U_FIX03: 긴 결과와 펼침은 하단만 늘리고 상단 위치·높이와 문서 폭을 보존한다.
                    top=detail.locator(":scope > .detail-layout")
                    results=detail.locator(":scope > .detail-results:last-child")
                    expect(results.get_by_role("heading",name="운영 배치 결과")).to_have_count(1)
                    expect(detail.get_by_role("heading",name="운영 배치 결과")).to_have_count(1)
                    expect(top.get_by_role("heading",name="바로가기")).to_be_visible()
                    expect(top.locator(".detail-guidance li")).to_have_text(["대회 정보는 하루 3회 데이터 자동 수집","신규 등록은 등록 즉시 정보 수집","수동으로 수집이 필요한 경우 대회 체크 후 정보 갱신"])
                    geometry="e=>[e.offsetLeft,e.offsetTop,e.offsetWidth,e.offsetHeight]"
                    baseline=top.evaluate(geometry)
                    assert results.evaluate("e=>e.offsetWidth")==baseline[2]
                    assert results.bounding_box()["y"]>=top.bounding_box()["y"]+baseline[3]
                    original=results.locator("h3 + p").first.inner_text()
                    results.locator("h3 + p").first.evaluate("(e,t)=>e.textContent=t.repeat(30)",original)
                    collapsed=results.evaluate("e=>e.offsetHeight")
                    for summary in detail.locator(".batch-values summary").all():
                        summary.click()
                        assert summary.evaluate("e=>e.parentNode.open")
                        assert results.evaluate("e=>e.offsetHeight")>collapsed
                        assert top.evaluate(geometry)==baseline
                        assert detail.evaluate("e=>e.scrollWidth<=e.clientWidth+1 && document.documentElement.scrollWidth<=innerWidth")
                        summary.click()
                    results.locator("h3 + p").first.evaluate("(e,t)=>e.textContent=t",original)
                    # 261209TT001U_FIX03: 신청 제목과 두 링크가 화면 폭에 맞게 배치되는지 확인한다.
                    heading=top.get_by_role("heading",name="내가 신청한 대회")
                    if width >= 1024:
                        expect(heading).to_be_visible()
                        assert heading.bounding_box()["y"] < top.locator(".detail-application input").bounding_box()["y"]
                    else:
                        expect(heading).to_have_count(0)
                    expect(top.locator(".detail-links a")).to_have_count(2)
                    check=detail.get_by_role("checkbox",name="내가 신청한 대회")
                    with page.expect_response(lambda r: r.url.endswith("/api/application") and r.status==200):
                        check.check()
                    expect(check).to_be_enabled()
                    assert page.request.get(f"http://127.0.0.1:{server.server_port}/api/targets").json()[0]["applied"]
                    with page.expect_response(lambda r: r.url.endswith("/api/application") and r.status==200):
                        check.uncheck()
                    expect(check).to_be_enabled()
                    if width in (390,1280) and os.getenv("TRITRACK_CAPTURE_DIR"):
                        name="mobile" if width==390 else "desktop"
                        detail.screenshot(path=str(Path(os.environ["TRITRACK_CAPTURE_DIR"]) / f"261209-FIX03-{name}.png"))
                page.evaluate("""() => {
                    const t=structuredClone(targets[0]), course="긴종목이름".repeat(24);
                    t.name="긴대회이름".repeat(35);t.confirmed.rows[course]={close:{value:"2027-05-22"}};
                    t.instagram="https://www.instagram.com/"+"a".repeat(30);details(t);
                }""")
                expect(detail.get_by_role("link",name="인스타그램 바로가기")).to_have_attribute("href","https://www.instagram.com/"+"a"*30)
                for width in (390,1023,1024,1280):
                    page.set_viewport_size({"width":width,"height":900})
                    assert detail.evaluate("""e=>[e,...e.querySelectorAll(".detail-card,.detail-results,.detail-links,h2+p")]
                        .every(n=>n.scrollWidth<=n.clientWidth+1) && document.documentElement.scrollWidth<=innerWidth""")
                title=detail.locator(".detail-introduction p")
                assert title.evaluate("e=>e.offsetHeight>parseFloat(getComputedStyle(e).lineHeight)*1.5")
                left=detail.locator(".detail-cards").bounding_box()
                right=detail.locator(".detail-application h3").bounding_box()
                assert title.bounding_box()["y"]+title.bounding_box()["height"] <= left["y"] == right["y"]
                # 261209TT001U_FIX03: 세 링크와 공백 없는 긴 링크 문구의 실제 줄바꿈을 확인한다.
                links=detail.locator(".detail-links a")
                expect(links).to_have_count(3)
                before=links.first.bounding_box()["height"]
                links.first.evaluate("a=>a.textContent='LongLink'.repeat(35)")
                assert links.first.bounding_box()["height"]>before
                assert links.first.evaluate("a=>a.scrollWidth<=a.clientWidth+1")
                browser.close()
        finally:
            release.set()
            server.shutdown()
            thread.join()
    main(args,transport=transport)
    assert len(messages)==1
    # A fresh registration with missing evidence pauses until an actual edit.
    manager.delete(1)
    target=manager.save(NAME,*PAIR,True)
    html = "<main>준비 중</main>"
    main(args,transport=transport)
    assert messages[-1].endswith("대회일자 미확인\n접수기간 미확인")
    manager.save(NAME,*PAIR,True,target)
    main(args,transport=transport)
    assert len(messages)==2 and manager.view()[0]["registration_failed"]=="Y"
    manager.save(NAME,*PAIR,True,target,sport="마라톤")
    assert manager.view()[0]["registration_failed"]=="N"
    main(args,transport=transport)
    assert len(messages)==3 and messages[1]==messages[2]
    manager.save(NAME,*PAIR,True,target,sport="기타")
    html=GUIDE
    main(args,transport=transport)
    assert len(messages)==4 and "대회 최초 등록" in messages[-1]
    with closing(sqlite3.connect(production)) as db:
        assert db.execute("SELECT COUNT(*) FROM registration_failures WHERE target=?", (target,)).fetchone()==(2,)
        assert db.execute("SELECT COUNT(*) FROM deliveries WHERE outcome='success'").fetchone()==(4,)


def test_migrated_confirmation_and_precision(tmp_path):
    from src.tritrack import registration_schema, save_edition, setup
    with closing(sqlite3.connect(tmp_path/"old-batch")) as db, db:
        setup(db,"production",[])
        old = {"공통":{"event_start":"2022-02-13","core_guide":True,"evidence":{},
                     "start":"2022-01-01T15:00:00+09:00","close":"2022-01-21"}}
        db.execute("INSERT INTO editions VALUES(?,?,?)",(1,4,json.dumps(old)))
        registration_schema(db)
        incoming = json.loads(json.dumps(old))
        incoming["공통"]["start"] = "2022-01-01"
        save_edition(db,1,NAME,4,incoming,"",PAIR[0],"2026-01-01",registered=True)
        assert db.execute("SELECT COUNT(*) FROM previews").fetchone()==(0,)
        saved=json.loads(db.execute("SELECT details FROM editions").fetchone()[0])
        assert saved["공통"]["start"] == old["공통"]["start"]
        incoming["공통"]["close"] = "2022-01-23"
        save_edition(db,1,NAME,4,incoming,"",PAIR[0],"2026-01-01",registered=True)
        assert "접수기간 변경" in render(json.loads(db.execute("SELECT message FROM previews").fetchone()[0]))
