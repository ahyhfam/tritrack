from dataclasses import replace
import json
from urllib.error import HTTPError

import pytest

from src.race_plans import PLANS, SOURCES
from src.tritrack import PAIRS, main
from src.tritrack_public import Sources, public_snapshot


def test_cli_reuses_host_format_and_only_fills_missing_fee(tmp_path, monkeypatch, capsys):
    name = "한빛하프마라톤"
    guide, notice, host = [f"https://fixture.invalid/{p}" for p in ("guide", "notice", "host")]
    plan = replace(PLANS["서울하프마라톤"], primary=(guide, notice), urls=(host,))
    monkeypatch.setitem(PLANS, name, plan)
    monkeypatch.setitem(SOURCES, name, plan.primary)
    monkeypatch.setitem(PAIRS, plan.primary, name)
    when = "2090년 4월 26일 오전 7시 30분"
    base = (f"2090 {name} 대회일시 {when} Half 참가신청 : 2090년 1월 1일 오전 9시~ ※ 선착순 마감 "
            "10km 참가신청 : 2090년 1월 2일 오전 9시~ ※ 선착순 마감 하프 참가비 무료 ")
    pages = {guide:base + "10K 참가비 30,000원", notice:"공지사항",
             host:f"대회명 2090 {name} 일 시 {when} 하프 참가비 50,000원 10K 참가비 30,000원"}
    calls = []
    def read(url):
        calls.append(url)
        page = pages[url]
        if isinstance(page, Exception):
            raise page
        return page

    import sqlite3
    registry = tmp_path / "registry"
    with sqlite3.connect(registry) as db:
        db.execute("CREATE TABLE targets(id,name,active,guide,notice)")
        db.execute("INSERT INTO targets VALUES(1,?,1,?,?)", (name, guide, notice))
    args = ["--db", str(tmp_path / "preview")]
    main(args + ["--import-targets",str(registry)])
    capsys.readouterr()
    def run():
        calls.clear()
        main(args, collector=lambda n, _: public_snapshot(n, True, read))
        return json.loads(capsys.readouterr().out)

    result = run()
    assert calls == [guide, notice] and len(result["previews"]) == 1
    pages[guide] = base + "10K 참가비 미공개"
    result = run()
    assert calls == [guide, notice, host] and len(result["previews"]) == 1
    observed = result["targets"][0]["observed"]
    assert observed["하프"]["fee"] == 0 and observed["10K"]["fee"] == 30000
    assert observed["하프"]["field_status"]["fee"] == "근거 불일치"
    proof = observed["10K"]["evidence"]["fee"]
    assert proof["url"] == host and proof["at"].endswith("+09:00") and "보완" in proof["reason"]
    assert observed["10K"]["evidence"]["start"]["url"] == guide
    original = pages[host]
    for value in (original.replace("30,000원", "50,000원"), original.replace("10K", "5K"),
                  original.replace("30,000원", "미공개"), original.replace("2090", "2089"),
                  HTTPError(host, 503, "", {}, None)):
        pages[host] = value
        data = run()["targets"][0]
        assert calls == [guide, notice, host]
        assert data["verified"][0]["courses"]["10K"]["fee"] == 30000
    assert any(r["status"] == "HTTP 503" for r in data["sources"])


def test_request_scope_and_limit():
    plan = PLANS["서울하프마라톤"]
    calls = []
    def read(url):
        calls.append(url)
        raise OSError("offline")
    sources = Sources(read, plan.primary, plan)
    for url in (plan.urls[0] + "?extra=1", PLANS["고양특례시하프마라톤"].urls[0]):
        with pytest.raises(ValueError):
            sources.get(url)
    for _ in range(2):
        with pytest.raises(OSError):
            sources.get(plan.urls[0])
    assert calls == list(plan.urls)
