import sqlite3

import pytest

from src.tritrack import batch, setup
from src.tritrack_slack import main


@pytest.mark.parametrize("outcome", ["success", "failed", "unknown"])
def test_manual_delivery(tmp_path, monkeypatch, outcome, capsys):
    path = tmp_path / "preview"
    db = sqlite3.connect(path)
    setup(db, "fixture", None)
    batch(db, False)
    before = list(db.iterdump())
    monkeypatch.setenv("TRITRACK_APPROVED_TEST_CHANNEL", "CTEST")
    monkeypatch.setenv("TRITRACK_SLACK_BOT_TOKEN", "fixture-secret")
    calls = []
    for kind in ("registration", "error"):
        args = ["--db", str(path), "--channel", "CTEST", "--event", kind]

        def fake(channel, event, token):
            calls.append(kind)
            assert channel == "CTEST" and token == "fixture-secret"
            with pytest.raises(SystemExit):
                main(args + ["--test-mode"], fake)
            if kind == "registration":
                assert len(event["접수일정"]) == 3 and event["출처"].startswith("https://")
            else:
                assert event["실행ID"] and event["발생시각"].endswith("+09:00")
                assert event["실패"][0]["단계"] == "수집"
            if outcome == "unknown":
                raise TimeoutError(token)
            return outcome

        with pytest.raises(SystemExit):
            main(args, fake)
        with pytest.raises(SystemExit):
            main(args + ["--test-mode", "--channel", "COTHER"], fake)
        for _ in range(2):
            assert main(args + ["--test-mode"], fake) == int(outcome != "success")
    assert calls == ["registration", "error"]
    assert db.execute("SELECT outcome FROM test_deliveries").fetchall() == [(outcome,)] * 2
    assert [line for line in db.iterdump() if 'test_deliveries' not in line] == before
    captured = capsys.readouterr()
    assert "fixture-secret" not in captured.out + captured.err + str(list(db.iterdump()))
    db.close()


@pytest.mark.parametrize(("response", "expected"), [
    ({"ok": True, "channel": "CTEST", "ts": "1.2"}, "success"),
    ({"ok": False, "error": "missing_scope"}, "failed"),
    ({"ok": True, "channel": "COTHER", "ts": "1.2"}, "unknown"),
    ({"ok": False, "error": "internal_error"}, "unknown"),
])
def test_adapter_offline(monkeypatch, response, expected):
    import io
    import json
    from src import tritrack_slack

    class OfflineOpener:
        def open(self, request, timeout):
            assert request.full_url == "https://slack.com/api/chat.postMessage"
            assert request.get_header("Authorization") == "Bearer synthetic"
            assert json.loads(request.data)["channel"] == "CTEST"
            return io.BytesIO(json.dumps(response).encode())

    monkeypatch.setattr(tritrack_slack, "build_opener", lambda *args: OfflineOpener())
    assert tritrack_slack.slack("CTEST", {"title": "fixture"}, "synthetic") == expected


def test_interruption_keeps_claim(tmp_path, monkeypatch):
    from src.tritrack_slack import send
    monkeypatch.setenv("TRITRACK_APPROVED_TEST_CHANNEL", "CTEST")
    monkeypatch.setenv("TRITRACK_SLACK_BOT_TOKEN", "synthetic")
    path = tmp_path / "preview"
    db = sqlite3.connect(path)
    setup(db, "fixture", None)
    db.close()

    def interrupted(*args):
        raise KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        send(path, "error", True, "CTEST", interrupted)
    assert send(path, "error", True, "CTEST", interrupted) == "unknown"
