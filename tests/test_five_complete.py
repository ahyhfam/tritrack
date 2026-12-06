"""Count HTTP opens at the normal CLI entry point using only in-memory HTML."""
from email.message import Message
from io import BytesIO
import json

import pytest

from src.cherry_source import LIST
from src.race_fields import gaps
from src.race_plans import SOURCES
from src.tritrack import main
from src.tritrack_sources import FIXTURE


@pytest.mark.parametrize("fee_in_notice", [False, True])
def test_complete_five_main_paths(tmp_path, monkeypatch, capsys, fee_in_notice):
    pages = {}
    expected = []
    for name, (guide, notice) in SOURCES.items():
        if name == "경주벚꽃마라톤":
            pages[guide] = (FIXTURE / "guide.html").read_text()
            pages[LIST] = (FIXTURE / "list.html").read_text()
            if fee_in_notice:
                pages[guide] = pages[guide].replace("5K - 30,000원", "5K - 미공개")
                pages[LIST] += '<a href="?abmode=view&amp;code=B5&amp;no=12388">제33회 경주벚꽃마라톤대회 5K 참가비 무료</a>'
            expected.extend((guide, LIST))
            continue
        identity = {"양평마라톤": "제28회 양평이봉주마라톤", "쉬엄쉬엄 한강 3종 축제": "제3회 " + name}.get(name, "2026 " + name)
        course = "하프코스" if name == "양평마라톤" else "10K"
        opening = "2025년 12월 1일 오전 9시"
        pages[guide] = (f"대회명 {identity} 대회일시 2026년 4월 26일 오전 7시 참가부문 {course}; "
                        f"{'10km' if name == '서울하프마라톤' else course} 참가신청 : {opening}~ ※ 선착순 마감 "
                        f"{course} 접수 시작 {opening} {course} 접수 마감 선착순 마감")
        fee = f"{course} 참가비 무료"
        if fee_in_notice:
            pages[notice] = f"<a>{identity} {fee}</a>"
        else:
            pages[guide] += " " + fee
            pages[notice] = "공지사항"
        expected.extend((guide, notice))

    calls = []
    class Offline:
        def open(self, url, timeout):
            calls.append(url)
            data = BytesIO(pages.get(url, "").encode())
            data.headers = Message()
            return data
    monkeypatch.setattr("src.tritrack_sources.build_opener", lambda *_: Offline())
    main(["--live", "--db", str(tmp_path / "isolated.sqlite")])
    targets = json.loads(capsys.readouterr().out)["targets"]
    assert calls == expected
    assert len(targets) == 5
    for target in targets:
        assert target["verified"] and not gaps(target["verified"][0]["edition"], target["observed"])
