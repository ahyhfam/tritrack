"""Run the private race manager on loopback."""
import re
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from time import monotonic

from .observability import WebMetrics
from pathlib import Path

from .race_batch_view import snapshot
from .race_manual import Manual, public_snapshot
from .race_review import apply_history, decide
from .race_certificate import import_result
from .race_records import Records, RecordConflict
from .race_dashboard import add_capacities
from .race_manager import Busy, Manager, SourceChange

ASSETS = Path(__file__).with_name("race_ui")


def handler(manager, batch_db=None, collector=public_snapshot, certificate_urls=()):
    manual = Manual(manager, batch_db, collector)
    records = Records(manager)
    metrics = WebMetrics()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            # The default access log contains the raw request target.
            pass

        def handle_one_request(self):
            self.status = 500
            self.started = None
            try:
                super().handle_one_request()
            finally:
                if self.started is not None:
                    route = self.path.partition("?")[0]
                    if route.startswith("/api/"):
                        if route not in ("/api/targets", "/api/refresh"):
                            route = "/api/other"
                        method = self.command if self.command in ("GET","POST","PUT","PATCH","DELETE","HEAD","OPTIONS") else "OTHER"
                        metrics.observe(route, method, self.status, monotonic()-self.started)

        def parse_request(self):
            valid = super().parse_request()
            if valid:
                self.started = monotonic()
            return valid

        def send_response(self, code, message=None):
            self.status = code
            super().send_response(code, message)

        def send(self, status, content, mime="application/json"):
            body = content if isinstance(content, bytes) else json.dumps(content, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", mime + "; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; img-src 'self' data:; object-src 'none'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def local(self):
            return self.headers.get("Host") in (f"127.0.0.1:{self.server.server_port}",
                                                 f"localhost:{self.server.server_port}")

        def do_GET(self):
            try:
                self.get()
            except Exception:
                self.send(500, {"error": "조회 실패"})

        def get(self):
            if not self.local():
                return self.send(403, {})
            if self.path == "/api/records":
                return self.send(200, records.list())
            # 261207TT002C_FIX04: 기록증은 기존 비공개 검사 뒤 정확한 단일 이미지 경로에서만 제공한다.
            match = re.fullmatch(r"/record-certificate/([0-9a-f]{32})", self.path)
            if match:
                row = records.certificate(match[1])
                return self.send(200, row[0], "image/jpeg") if row else self.send(404, {})
            if self.path.startswith("/record-photo/"):
                parts = self.path.split("/")
                row = records.photo(*parts[2:]) if len(parts) == 4 else None
                return self.send(200, row[0], "image/jpeg") if row else self.send(404, {})
            if self.path in ("/api/dashboard-targets","/api/targets"):
                targets = manager.view()
                results = snapshot(batch_db, targets)
                applications = records.applied() if targets else set()
                for target in targets:
                    target["production"] = results[target["id"]]
                    apply_history(target)
                    target['applied'] = (target['id'], target['confirmed']['edition'], target['guide'], target['notice']) in applications
                if self.path == "/api/dashboard-targets":
                    add_capacities(batch_db, targets)
                return self.send(200, targets)
            # 261206TT009U_FIX02: 두 승인 PNG만 고정 로컬 경로로 제공한다.
            asset = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                     "/records.js": ("records.js", "text/javascript"), "/records.css": ("records.css", "text/css"),
                     "/style.css": ("style.css", "text/css"),
                     "/hero-original-desktop.png": ("hero-original-desktop.png", "image/png"),
                     "/hero-original-mobile.png": ("hero-original-mobile.png", "image/png")}.get(self.path)
            # 261207TT002C_FIX01: 인증서 장식과 등록 아이콘의 고정 경로만 추가한다.
            if self.path.startswith("/approved-002c/"):
                name = self.path.removeprefix("/approved-002c/")
                if name in {
                    "hero-hangang.png", "wordmark.png", "icon-calendar.png", "icon-quotas.png",
                    "icon-registration.png", "icon-gear.png", "icon-recent-records.png",
                    "registration-shoe.png", "memo-pin-left.png", "memo-pin-right.png",
                    "certificate-ribbon-top.png", "certificate-ribbon-bottom.png",
                    "certificate-emblem.png", "certificate-medal.png", "icon-record-entry.png",
                }:
                    asset = (f"approved_002c/{name}", "image/png")
            if asset:
                return self.send(200, (ASSETS / asset[0]).read_bytes(), asset[1])
            self.send(404, {})

        def do_POST(self):
            if (not self.local() or self.headers.get("Content-Type") != "application/json" or
                    self.headers.get("Origin") not in (None, "http://" + self.headers["Host"])):
                return self.send(403, {})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                # 261207TT002C_FIX04: 2MiB 여섯 장의 base64와 기존 JSON 여유 64KiB.
                limit = 6 * 2796204 + 65536 if self.path in ('/api/record-preview','/api/record-save','/api/record-update') else 65536
                if not 0 < size <= limit:
                    raise ValueError("요청 크기를 확인하세요.")
                data = json.loads(self.rfile.read(size))
                if self.path == "/api/record-import":
                    result = import_result(data["url"], data["bib"], certificate_urls)
                elif self.path == "/api/application":
                    result = records.application(data)
                elif self.path == "/api/record-preview":
                    result = records.preview(data)
                elif self.path == "/api/record-save":
                    result = records.save(data)
                elif self.path in ("/api/record-update", "/api/record-delete"):
                    result = records.change(data, delete=self.path == "/api/record-delete")
                elif self.path == "/api/targets":
                    result = manager.save(data["name"], data["guide"], data["notice"], data["active"], data.get("id"), data.get("confirmation"), data.get("sport"))
                elif self.path == "/api/review":
                    result = decide(manager,batch_db,data)
                elif self.path == "/api/delete":
                    result = manager.delete(data["id"])
                elif self.path == "/api/refresh":
                    if set(data) != {"ids", "token"}:
                        raise ValueError("대회 ID와 요청 번호를 확인하세요.")
                    result = manual.preview(data["ids"], data["token"])
                elif self.path == "/api/confirm":
                    result = manual.confirm(data["token"])
                elif self.path == "/api/cancel":
                    result = manual.cancel(data["token"])
                else:
                    return self.send(404, {})
            # 261205TT004C_FIX01: 일반 저장과 원본 분리 확인 응답을 구분한다.
            except SourceChange as exc:
                return self.send(409, {"change": exc.details})
            except (Busy, RecordConflict) as exc:
                return self.send(409, {"error": str(exc)})
            except (ValueError, TypeError, KeyError, AttributeError) as exc:
                return self.send(400, {"error": str(exc)})
            except Exception:
                return self.send(500, {"error": "처리 실패"})
            self.send(200, {"result": result})
    return Handler


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=Path.home()/".tritrack-web"/"development.sqlite")
    parser.add_argument("--fixture", type=Path, help="외부 요청 없는 fixture 모드 · 경주 HTML 디렉터리")
    parser.add_argument("--port", type=int, default=8040)
    parser.add_argument("--batch-db", type=Path, help="운영 실수집 SQLite (읽기 전용)")
    parser.add_argument("--certificate-url", action="append", default=[], help="공개 조회가 허용된 공식 기록표 HTTPS URL (반복 가능)")
    args = parser.parse_args()
    if args.batch_db and (args.batch_db.resolve() == args.db.resolve() or
                          (args.db.exists() and args.batch_db.exists() and args.db.samefile(args.batch_db))):
        parser.error("웹 등록 DB와 배치 DB는 별도 경로를 지정하세요.")
    if args.batch_db and args.batch_db.resolve() == args.db.with_name(args.db.name + ".records.sqlite").resolve():
        parser.error("개인 기록 DB와 배치 DB는 별도 경로를 지정하세요.")
    collector = public_snapshot
    if args.fixture is not None:
        def collector(name, live):
            return public_snapshot(name, False, fixture=args.fixture)
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler(Manager(args.db), args.batch_db, collector, args.certificate_url)) as server:
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
