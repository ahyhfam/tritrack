import json
from datetime import datetime

import pytest

from src import main
from src.common import metrics
from src.common.logger import get_logger


@pytest.mark.parametrize("failures", [0, 2])
def test_metrics(monkeypatch, failures):
    calls = []
    monkeypatch.setenv("PUSHGATEWAY_URL", "http://pushgateway:9091")
    monkeypatch.setattr(metrics, "pushadd_to_gateway", lambda url, **kw: calls.append((url, kw)))
    metrics.publish(2.5, 3, failures, None if failures else 123)
    [(url, options)] = calls
    assert (url, options["job"]) == ("http://pushgateway:9091", "tritrack_batch")
    values = options["registry"].get_sample_value
    assert values("tritrack_batch_duration_seconds") == 2.5
    assert values("tritrack_batch_success_count") == 3
    assert values("tritrack_batch_failure_count") == failures
    assert values("tritrack_batch_last_success_timestamp_seconds") == (None if failures else 123)


@pytest.mark.parametrize("failures", [0, 1])
def test_push_failure_preserves_result(monkeypatch, tmp_path, capsys, failures):
    def offline(*args):
        raise OSError("offline")

    monkeypatch.setattr(main, "publish", offline)
    path = tmp_path / "logs" / "app.log"
    assert main.main(lambda: (1, failures), get_logger(path)) == int(bool(failures))
    output = capsys.readouterr().out
    assert path.read_text() == output
    rows = [json.loads(line) for line in output.splitlines()]
    for row in rows:
        assert set(row) == {"timestamp", "level", "service", "message", "extra"}
        assert datetime.fromisoformat(row["timestamp"]).utcoffset().total_seconds() == 0
        assert row["service"] == "tritrack-batch"
    assert rows[-1]["level"] == "WARNING"
    assert rows[-1]["extra"]["error"] == "offline"
    assert rows[1]["extra"]["failures"] == failures
