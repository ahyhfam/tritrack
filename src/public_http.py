"""Bounded, address-pinned access to public competition pages."""
from http.client import HTTPConnection, HTTPSConnection
import ipaddress
import multiprocessing
import re
import socket
from time import monotonic
from urllib.error import HTTPError
from urllib.parse import urljoin, urlsplit


def public_ip(value):
    address = ipaddress.ip_address(value)
    if (not address.is_global or address.is_multicast or
            getattr(address, "ipv4_mapped", None) or getattr(address, "sixtofour", None)
            or getattr(address, "teredo", None) or
            address.version == 6 and address not in ipaddress.ip_network("2000::/3")):
        raise ValueError("공개 목적지만 허용됩니다.")


def validate(url):
    parts = urlsplit(url)
    host = (parts.hostname or "").rstrip(".").lower()
    if (parts.scheme not in ("http", "https") or not host or parts.username is not None
            or parts.password is not None or parts.fragment or "\\" in url
            or any(ord(c) < 33 or ord(c) == 127 for c in url) or parts.port == 0):
        raise ValueError("공식 HTTP(S) 주소를 확인하세요.")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if (not re.fullmatch(r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z][a-z0-9-]*", host)
                or host.endswith((".localhost", ".local", ".internal", ".lan", ".home.arpa"))):
            raise ValueError("공개 호스트명을 확인하세요.")
    else:
        public_ip(host)
    return parts


def destinations(parts):
    port = parts.port or (443 if parts.scheme == "https" else 80)
    addresses = socket.getaddrinfo(parts.hostname, port, type=socket.SOCK_STREAM)
    if not addresses:
        raise ValueError("공개 목적지 확인 필요")
    for _, _, _, _, endpoint in addresses:
        public_ip(endpoint[0])
    return addresses


def resolve_public(url):
    try:
        state, _ = bounded_result(url, None, monotonic() + 5)
    except (OSError, EOFError) as exc:
        raise ValueError("공개 목적지 확인 필요") from exc
    if state != "ok":
        raise ValueError("공개 목적지 확인 필요")


def request(url, remaining):
    for index in range(min(remaining, 5)):
        parts = validate(url)
        secure = parts.scheme == "https"
        port = parts.port or (443 if secure else 80)
        addresses = destinations(parts)
        family, kind, proto, _, endpoint = addresses[0]
        def connect(*args):
            sock = socket.socket(family, kind, proto)
            try:
                sock.settimeout(5)
                sock.connect(endpoint)
                return sock
            except BaseException:
                sock.close()
                raise
        conn = (HTTPSConnection if secure else HTTPConnection)(parts.hostname, port, timeout=5)
        conn._create_connection = connect
        try:
            target = parts._replace(scheme="", netloc="", path=parts.path or "/").geturl()
            # 261207TT001U_FIX01: 공개 GET에 실제 수집 제품을 식별한다.
            conn.request("GET", target, headers={"User-Agent": "TriTrack/1.0"})
            response = conn.getresponse()
            if response.status in (301, 302, 303, 307, 308):
                location = response.getheader("Location")
                if not location:
                    raise ValueError("리다이렉트 주소 없음")
                next_url = urljoin(url, location)
                next_parts = validate(next_url)
                if next_parts.hostname != parts.hostname:
                    raise ValueError("등록 호스트 밖의 리다이렉트")
                url = next_url
                continue
            if response.status != 200:
                raise HTTPError(url, response.status, "공식 출처 응답 오류", {}, None)
            body = response.read(2_000_001)
            if len(body) > 2_000_000:
                raise ValueError("응답 크기 초과")
            meta = re.search(br"charset=[\s\x22\x27]*([a-zA-Z0-9_-]+)", body[:4096], re.I)
            encoding = response.headers.get_content_charset() or (meta[1].decode() if meta else "utf-8")
            return body.decode(encoding), index + 1
        finally:
            conn.close()
    raise ValueError("리다이렉트 한도 초과")


def worker(pipe, url, remaining):
    try:
        if remaining is None:
            destinations(validate(url))
            pipe.send(("ok", None))
        else:
            pipe.send(("ok", request(url, remaining)))
    except HTTPError as exc:
        pipe.send(("http", exc.code))
    except Exception as exc:
        pipe.send(("error", type(exc).__name__))
    finally:
        pipe.close()


class PublicReader:
    def __init__(self):
        self.remaining = 20
        self.deadline = monotonic() + 45

    def __call__(self, url):
        validate(url)
        if self.remaining <= 0 or monotonic() >= self.deadline:
            raise TimeoutError("공식 출처 조회 한도")
        budget = min(5, self.remaining)
        self.remaining -= budget
        state, value = bounded_result(url, budget, self.deadline)
        if state == "http":
            raise HTTPError(url, value, "공식 출처 응답 오류", {}, None)
        if state != "ok":
            raise OSError(value)
        body, used = value
        self.remaining += budget - used
        return body


def bounded_result(url, budget, deadline):
    ctx = multiprocessing.get_context("spawn")
    recv, send = ctx.Pipe(duplex=False)
    process = ctx.Process(target=worker, args=(send, url, budget))
    with recv, send:
        process.start()
        send.close()
        try:
            if not recv.poll(min(8, max(0, deadline - monotonic()))):
                raise TimeoutError("공식 출처 응답 시간 초과")
            return recv.recv()
        finally:
            if process.is_alive():
                process.kill()
            process.join()
