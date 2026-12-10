from contextlib import closing
from datetime import datetime
from io import BytesIO
import json
import sqlite3
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest

from src import instagram
from src.cherry_source import KST
from src.race_manager import Manager
from src.race_manual import Manual
from src.race_enrollment import eligible
from src.race_plans import SOURCES
from src.tritrack import setup, batch
from src.tritrack_public import public_snapshot


@pytest.fixture
def graph(monkeypatch):
    requests = []
    responses = []
    monkeypatch.setenv("TRITRACK_META_VERSION", "v27.0")
    monkeypatch.setenv("TRITRACK_META_IG_USER_ID", "123456")
    monkeypatch.setenv("TRITRACK_META_USER_TOKEN", "dummy-private-token")

    class Opener:
        def open(self, request, timeout):
            parsed = urlsplit(request.full_url)
            assert (parsed.scheme, parsed.netloc, parsed.path) == (
                "https",
                "graph.facebook.com",
                "/v27.0/123456",
            )
            assert request.get_header("Authorization") == "Bearer dummy-private-token"
            assert "dummy-private-token" not in request.full_url
            params = parse_qs(parsed.query)
            assert set(params) == {"fields"}
            (fields,) = params["fields"]
            assert not any(k in fields for k in ("since", "until", "order("))
            requests.append(fields)
            status, result = responses.pop(0)
            data = BytesIO(json.dumps(result).encode())
            if status != 200:
                raise HTTPError(request.full_url, status, "fake", {}, data)
            return data

    monkeypatch.setattr(instagram, "build_opener", lambda *_: Opener())
    return requests, responses


def page(username, posts, after=None):
    media = {"data": posts}
    if after:
        media["paging"] = {"cursors": {"before": "prev", "after": after}}
    return 200, {"business_discovery": {"username": username, "media": media}}


def post(i, stamp, name):
    return dict(
        id=str(i),
        caption=f"제33회 {name} 공식 안내\n대회일자: 2099-04-03",
        timestamp=stamp,
        permalink=f"https://www.instagram.com/p/A{i}/",
    )


def test_shared_identity_web_manual_and_batch(graph, tmp_path, monkeypatch):
    monkeypatch.setattr("src.race_manager.resolve_public", lambda _: None)
    manager = Manager(tmp_path / "web")
    path = tmp_path / "batch"
    path.with_suffix(".lock").touch()
    names = {
        "고양특례시하프마라톤": "fixture_goyang",
        "경주벚꽃마라톤": "gj_cherry_marathon",
    }
    targets = [
        (
            manager.save(
                n,
                *SOURCES[n],
                True,
                instagram="https://instagram.com/" + u + "/?igsh=fixture",
            ),
            n,
            1,
            *SOURCES[n],
        )
        for n, u in names.items()
    ]
    stamp = datetime.now(KST).replace(microsecond=0).isoformat()
    requests, responses = graph

    def offline(*args):
        raise TimeoutError()

    with closing(sqlite3.connect(path)) as db:
        setup(db, "production", targets)
        for i, (n, u) in enumerate(names.items(), 1):
            responses.append(page(u, [post(i, stamp, n)]))
        manual = Manual(manager, path, offline)
        token = str(uuid4())
        results = manual.preview([r[0] for r in targets], token)
        assert [r["edition"] for r in results] == [33, 33]
        assert manual.confirm(token) == 2
        responses.extend(page(u, []) for u in names.values())
        batch(db, True, offline, targets=eligible(manager.path, db))
        assert db.execute(
            "SELECT COUNT(*) FROM editions WHERE edition=33"
        ).fetchone() == (2,)
        assert requests == [
            f"business_discovery.username({u}){{username,media.limit(30){{id,caption,timestamp,permalink}}}}"
            for u in list(names.values()) * 2
        ]
    with closing(manager.connect()) as db:
        assert "dummy-private-token" not in str(list(db.iterdump()))


def test_unordered_cursor_retry_and_dedup(graph):
    requests, responses = graph
    name = "고양특례시하프마라톤"
    u = "goyang"
    profile = "https://www.instagram.com/" + u
    old = post(1, "2020-01-01T12:00:00+09:00", name)
    current = post(2, "2026-12-04T12:00:00+09:00", name)
    newest = post(3, "2026-12-07T12:00:00+09:00", name)
    responses.extend(
        [
            page(u, [old, current], "cursor123"),
            (429, {"error": {"code": 4}}),
            page(u, [current, newest]),
        ]
    )
    with closing(sqlite3.connect(":memory:")) as db:

        def run(day):
            return instagram.collect(
                db,
                1,
                name,
                profile,
                False,
                False,
                f"2026-12-{day}T12:00:00+09:00",
                instagram.media_page,
            )

        assert run("08") is None
        checkpoint = db.execute(
            "SELECT completed,lo,hi,cursor,remaining FROM ig_scan"
        ).fetchone()
        assert checkpoint[0] is None and checkpoint[3:] == ("cursor123", 28)
        assert run("09") is None
        assert (
            db.execute(
                "SELECT completed,lo,hi,cursor,remaining FROM ig_scan"
            ).fetchone()
            == checkpoint
        )
        result = run("11")
        assert result[1]["대회"]["evidence"]["edition"]["url"].endswith("A3/")
        assert db.execute("SELECT COUNT(*) FROM ig_posts").fetchone() == (2,)
        assert requests[-1] == requests[-2] and ".after(cursor123)" in requests[-1]
        assert db.execute("SELECT completed FROM ig_scan").fetchone() == (
            checkpoint[2],
        )


@pytest.mark.parametrize(
    "response,expected",
    [
        (None, "자격 미설정"),
        ((200, {"business_discovery": None}), "대상 계정 조회 불가"),
        ((400, {"error": {"code": 190}}), "권한 필요"),
        ((429, {"error": {"code": 4}}), "요청 한도"),
        ((503, {"error": {"is_transient": True}}), "재시도"),
    ],
)
def test_official_web_survives(graph, tmp_path, monkeypatch, response, expected):
    name = "고양특례시하프마라톤"
    monkeypatch.setattr("src.race_manager.resolve_public", lambda _: None)
    manager = Manager(tmp_path / "registry")
    target = manager.save(
        name, *SOURCES[name], True, instagram="https://instagram.com/test_run"
    )
    if response:
        graph[1].append(response)
    else:
        monkeypatch.delenv("TRITRACK_META_USER_TOKEN")
    with closing(sqlite3.connect(":memory:")) as db:
        setup(db, "production", [(target, name, 1, *SOURCES[name])])
        db.execute("INSERT INTO editions VALUES(?,?,?)", (target, 2025, "{}"))
        batch(
            db,
            False,
            lambda *_: public_snapshot(name, False),
            targets=eligible(manager.path, db),
        )
        assert db.execute(
            "SELECT edition FROM editions ORDER BY edition"
        ).fetchall() == [(2025,), (2026,)]
        assert expected in manager.view()[0]["instagram_status"]
        assert bool(graph[0]) == bool(response)


def test_legacy_pending_cursor_restarts_same_interval(graph):
    _, responses = graph
    name = "테스트 대회"
    profile = "https://www.instagram.com/test_run"
    with closing(sqlite3.connect(":memory:")) as db:
        db.execute(
            "CREATE TABLE ig_scan(target,profile,completed,lo,hi,cursor,initial_scan,remaining,status,PRIMARY KEY(target,profile))"
        )
        db.execute(
            "INSERT INTO ig_scan VALUES(1,?,10,10,20,'legacy',0,30,'pending')",
            (profile,),
        )
        db.execute(
            "CREATE TABLE ig_posts(target,profile,id,posted,notice,PRIMARY KEY(target,profile,id))"
        )
        db.execute("INSERT INTO ig_posts VALUES(1,?,'existing',9,NULL)", (profile,))
        responses.append(page("test_run", [], "newCursor"))
        instagram.collect(
            db,
            1,
            name,
            profile,
            True,
            False,
            "2026-12-08T00:00:00+09:00",
            instagram.media_page,
        )
        assert ".after(" not in graph[0][0]
        assert db.execute("SELECT completed,lo,hi,cursor FROM ig_scan").fetchone() == (
            10,
            10,
            20,
            "newCursor",
        )
        assert db.execute("SELECT id FROM ig_posts").fetchone() == ("existing",)


def test_unusable_paging_preserves_checkpoint(graph):
    _, responses = graph
    responses.append(
        (
            200,
            {
                "business_discovery": {
                    "username": "race",
                    "media": {
                        "data": [],
                        "paging": {
                            "next": "https://unused.invalid/?access_token=secret"
                        },
                    },
                }
            },
        )
    )
    with closing(sqlite3.connect(":memory:")) as db:
        instagram.collect(
            db,
            1,
            "대회",
            "https://www.instagram.com/race",
            True,
            False,
            "2026-12-08T12:00:00+09:00",
            instagram.media_page,
        )
        assert db.execute("SELECT completed,status FROM ig_scan").fetchone() == (
            None,
            "공식 API 조회 재시도",
        )
        assert "secret" not in str(list(db.iterdump()))
