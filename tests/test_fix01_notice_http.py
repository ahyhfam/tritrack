from io import BytesIO
from pathlib import Path
import socket
from urllib.error import HTTPError
from urllib.request import ProxyHandler, build_opener

import pytest

from src import public_http
from src.tritrack_public import generic_snapshot

GUIDE = """<h2>2027봄대회 마스터즈</h2><p>일시/장소 2027. 2. 28.(일) 08:00</p>
<table><tr><th>종목</th><th>참가비</th></tr><tr><td>10km</td><td>60,000원</td></tr></table>"""
NOTICE = (Path(__file__).parent / "fixtures/public_notice_metadata.html").read_text()
PAIR = ("https://public.example/guide", "https://public.example/notice")


def collect(notice):
    return generic_snapshot("봄대회", PAIR, dict(zip(PAIR, (GUIDE, notice))).__getitem__)


def test_metadata_cannot_supply_edition():
    edition, rows, reason, _ = collect(NOTICE)
    assert edition == 2027 and rows["10km"]["race"].startswith("2027-02-28")
    assert rows["10km"]["fee"] == 60000 and reason
    assert "start" not in rows["10km"] and "close" not in rows["10km"]


@pytest.mark.parametrize(
    "notice",
    [
        NOTICE.replace("<span>2027", "<span>2028"),
        "<article><p>2028 봄대회 안내</p></article>",
    ],
)
def test_explicit_new_edition_is_held(notice):
    assert collect(notice)[:3] == (None, {}, "근거 불일치")


@pytest.mark.parametrize("status", [200, 400, 403, 429, 503])
def test_standard_and_pinned_get_bytes(monkeypatch, status):
    # 261207TT001U_FIX01: 같은 응답으로 실제 직렬화한 요청을 비교해 서버 원인과 구분한다.
    wire = []

    class MockSocket:
        def __init__(self, *args):
            wire.append(bytearray())

        def settimeout(self, seconds):
            pass

        def connect(self, addr):
            pass

        def setsockopt(self, *args):
            pass

        def close(self):
            pass

        def sendall(self, data):
            wire[-1].extend(data)

        def makefile(self, *args):
            return BytesIO(f"HTTP/1.1 {status} Test\r\nContent-Length: 2\r\n\r\nOK".encode())

    monkeypatch.setattr(socket, "socket", MockSocket)
    monkeypatch.setattr(
        socket,
        "getaddrinfo",
        lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 80))],
    )
    url = "http://public.example/kor/index.do?menu_id=00001809"

    def ordinary():
        with build_opener(ProxyHandler({})).open(url, timeout=5) as response:
            return response.read().decode()

    for fetch in (ordinary, lambda: public_http.request(url, 1)[0]):
        if status != 200:
            with pytest.raises(HTTPError) as exc:
                fetch()
            assert exc.value.code == status
        else:
            assert fetch() == "OK"

    def parse(raw):
        line, *fields = raw.decode("ascii").strip().split("\r\n")
        headers = {k.lower(): v for k, v in (f.split(": ", 1) for f in fields)}
        return line, headers

    standard, pinned = map(parse, wire)
    assert standard[0] == pinned[0] == "GET /kor/index.do?menu_id=00001809 HTTP/1.1"
    for name in ("host", "accept-encoding"):
        assert standard[1][name] == pinned[1][name]
    assert set(standard[1]) - set(pinned[1]) == {"connection"}
    assert pinned[1]["user-agent"] == "TriTrack/1.0"


def test_new_linked_notice_without_metadata_collision():
    clean = NOTICE.replace("6917", "17").replace("2099", "2027")
    assert collect(clean)[0] == 2027
    assert collect(clean.replace("<span>2027", "<span>2028"))[:3] == (None, {}, "근거 불일치")


def test_other_official_values_still_conflict():
    second = GUIDE.replace("60,000원", "70,000원")
    edition, rows, reason, _ = collect(second)
    assert edition == 2027 and "불일치" in reason
    assert rows["10km"]["field_status"]["fee"] == "근거 불일치"
