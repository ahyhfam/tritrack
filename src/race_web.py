"""Run the private race manager on loopback."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from time import monotonic

from .observability import WebMetrics
from pathlib import Path

from .race_batch_view import snapshot
from .race_manual import Manual, public_snapshot
from .race_review import apply_history, decide
from .race_manager import Busy, Manager, SourceChange

ASSETS = Path(__file__).with_name("race_ui")


def handler(manager, batch_db=None, collector=public_snapshot):
    manual = Manual(manager, batch_db, collector)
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
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; frame-ancestors 'none'")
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
            if self.path == "/api/targets":
                targets = manager.view()
                results = snapshot(batch_db, targets)
                for target in targets:
                    target["production"] = results[target["id"]]
                    apply_history(target)
                return self.send(200, targets)
            # 261206TT009U_FIX02: 두 승인 PNG만 고정 로컬 경로로 제공한다.
            asset = {"/": ("index.html", "text/html"), "/app.js": ("app.js", "text/javascript"),
                     "/style.css": ("style.css", "text/css"),
                     "/hero-original-desktop.png": ("hero-original-desktop.png", "image/png"),
                     "/hero-original-mobile.png": ("hero-original-mobile.png", "image/png")}.get(self.path)
            if asset:
                return self.send(200, (ASSETS / asset[0]).read_bytes(), asset[1])
            self.send(404, {})

        def do_POST(self):
            if (not self.local() or self.headers.get("Content-Type") != "application/json" or
                    self.headers.get("Origin") not in (None, "http://" + self.headers["Host"])):
                return self.send(403, {})
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= 65536:
                    raise ValueError("요청 크기를 확인하세요.")
                data = json.loads(self.rfile.read(size))
                if self.path == "/api/targets":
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
            except Busy as exc:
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
    args = parser.parse_args()
    if args.batch_db and (args.batch_db.resolve() == args.db.resolve() or
                          (args.db.exists() and args.batch_db.exists() and args.db.samefile(args.batch_db))):
        parser.error("웹 등록 DB와 배치 DB는 별도 경로를 지정하세요.")
    collector = public_snapshot
    if args.fixture is not None:
        def collector(name, live):
            return public_snapshot(name, False, fixture=args.fixture)
    with ThreadingHTTPServer(("127.0.0.1", args.port), handler(Manager(args.db), args.batch_db, collector)) as server:
        print(f"http://127.0.0.1:{server.server_port}", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
