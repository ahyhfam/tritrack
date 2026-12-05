"""격리 수집 DB의 읽기 전용 브라우저 미리보기."""
import argparse
from contextlib import closing
from datetime import datetime
from html import escape
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
import sqlite3

from .cherry_source import KST
from .tritrack import APP_ID, PAIRS, report


def display(value):
    if value is None or value == "":
        return "미확인"
    try:
        instant = datetime.fromisoformat(str(value))
        if instant.tzinfo:
            return instant.astimezone(KST).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        pass
    return escape(str(value))


def schedule(courses):
    if not courses:
        return "<p>일정 미확인</p>"
    rows = []
    for course, row in courses.items():
        values = (course, row.get("race"), row.get("start") or row.get("start_text") or row.get("원문 일정"),
                  row.get("close"))
        rows.append("<tr>" + "".join(f"<td>{display(v)}</td>" for v in values) + "</tr>")
    return ("<table><thead><tr><th>종목</th><th>대회일</th><th>접수 시작·원문</th><th>접수 마감</th>"
            "</tr></thead><tbody>" + "".join(rows) + "</tbody></table>")


def race_card(row):
    pair = (row["guide"], row["notice"])
    sources = []
    for label, url in zip(("요강", "공지"), pair):
        if pair in PAIRS:
            sources.append(f'<a href="{escape(url)}" rel="noreferrer">{label}</a>')
        else:
            sources.append(f"{label} {display(url)}")
    parts = [f'<article><h3>{display(row["name"])}</h3><p><strong>{display(row["status"])}</strong> '
             f'{display(row["reason"]) if row["reason"] else ""}</p>',
             f'<p>마지막 수집 (KST) {display(row["at"])} · 공식 출처 {" · ".join(sources)}</p>',
             "<h4>최근 수집 자료</h4>", schedule(row["observed"])]
    for edition in row["verified"]:
        parts.extend([f'<h4>검증된 회차 · {display(edition["edition"])}</h4>', schedule(edition["courses"])])
    return "".join(parts) + "</article>"


def message(item):
    parts = [f'<article><h3>{display(item["title"])}</h3>']
    for key, value in item.items():
        if key == "실패":
            for fault in value:
                parts.append("<p>" + " · ".join(f"{display(k)} {display(v)}" for k, v in fault.items()) + "</p>")
        elif key != "title":
            parts.append(f"<p>{display(key)} · {display(', '.join(value) if isinstance(value, list) else value)}</p>")
    return "".join(parts) + "</article>"


def page(path):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        if db.execute("PRAGMA application_id").fetchone()[0] != APP_ID:
            raise ValueError("전용 미리보기 DB를 지정하세요.")
        mode, = db.execute("SELECT mode FROM settings").fetchone()
        data = report(db)
        deliveries = []
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='test_deliveries'").fetchone():
            deliveries = db.execute("SELECT kind,channel,at,outcome FROM test_deliveries ORDER BY at").fetchall()
        delivery_status = "".join("<p>" + " · ".join(map(display, row)) + "</p>" for row in deliveries)

    return ("""<!doctype html><html lang="ko"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>대회 수집 미리보기</title>
<style>body{font:16px/1.5 system-ui,sans-serif;margin:auto;padding:2rem;max-width:68rem;color:#182c39;
background:#f4f7f7}article{background:white;border:1px solid #b6c9ca;border-radius:.6rem;padding:1rem;
margin:1rem 0;overflow:auto}h3,h4{margin:.6rem 0}table{border-collapse:collapse;width:100%}
th,td{text-align:left;padding:.4rem;border-bottom:1px solid #d6e0e0}a{color:#00595a}</style>
<main><h1>대회 수집 미리보기</h1>""" + f"<p>{display(mode)} · 시작 시점의 저장 자료 · 한국시간 (KST)</p>"
            + "<h2>대회별 일정</h2>" + "".join(map(race_card, data["targets"]))
            + "<h2>Slack 미리보기</h2>" + (delivery_status or "<p>실제 발송 미실시</p>")
            + ("".join(map(message, data["previews"])) or "<p>저장된 메시지 없음</p>") + "</main></html>").encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--port", type=int, default=8042)
    args = parser.parse_args()
    try:
        content = page(args.db)
    except (sqlite3.Error, ValueError) as exc:
        parser.error(str(exc))

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.headers.get("Host") != f"127.0.0.1:{self.server.server_port}" or self.path != "/":
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

    with HTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
