"""Operational telemetry contains only bounded categories and generated identifiers."""
from collections import Counter
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from http.client import HTTPException
import json
import os
import sys
from pathlib import Path
from threading import Lock
from time import monotonic
from urllib.error import HTTPError
from uuid import uuid4

from prometheus_client import CollectorRegistry, Histogram, write_to_textfile

from .cherry_source import KST

current_run = ContextVar("current_run", default=None)


def directory():
    return Path(os.environ.get("TRITRACK_TELEMETRY_DIR", "logs"))


class Run:
    def __init__(self, trigger):
        self.trigger = trigger
        self.id = str(uuid4())
        self.counts = Counter()
        self.slot = 0
        self.stage = "setup"
        self.delivery_failed = False

    def emit(self, event, **fields):
        record = dict(timestamp=datetime.now(KST).isoformat(), run_id=self.id,
                      trigger=self.trigger, event=event, **fields)
        folder = directory()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            with (folder / "operations.log").open("a", encoding="utf-8") as stream:
                stream.write(json.dumps(record, separators=(",", ":")) + "\n")
        except OSError:
            # Collection and delivery must remain independent of monitoring storage.
            print("TriTrack telemetry write failed", file=sys.stderr)

    def target(self, outcome, reason):
        self.counts[outcome] += 1
        self.emit("target", slot=self.slot, outcome=outcome, reason=reason)


@contextmanager
def execution(run):
    if run is None:
        yield
        return
    token = current_run.set(run)
    started = monotonic()
    run.emit("start")
    outcome = "failed"
    try:
        yield
        outcome = "failed" if run.delivery_failed else "completed"
    finally:
        current_run.reset(token)
        run.emit("end", outcome=outcome, stage=run.stage, elapsed_ms=round((monotonic()-started)*1000, 3),
                 finished_ms=int(datetime.now(KST).timestamp()*1000), targets=sum(run.counts.values()),
                 **{k:run.counts[k] for k in ("success","review","failed","skipped")})


@contextmanager
def source_request(group):
    run = current_run.get()
    if run is None:
        yield
        return
    start = monotonic()
    outcome = "ok"
    try:
        yield
    except (OSError, ValueError, HTTPException) as exc:
        if isinstance(exc, HTTPError) and exc.code == 403:
            outcome = "forbidden"
        elif isinstance(getattr(exc, "reason", exc), TimeoutError):
            outcome = "timeout"
        else:
            outcome = "error"
        raise
    finally:
        run.emit("source", slot=run.slot, group=group, outcome=outcome,
                 elapsed_ms=round((monotonic()-start)*1000, 3))


class WebMetrics:
    def __init__(self):
        self.registry = CollectorRegistry()
        self.latency = Histogram("tritrack_api_seconds", "Web API request duration",
                                 ("route","method","status"), registry=self.registry,
                                 buckets=(.005,.01,.025,.05,.1,.25,.5,1,2.5,5,10,30))
        self.lock = Lock()
        self.publish()

    def publish(self):
        folder = directory()
        try:
            folder.mkdir(parents=True, exist_ok=True)
            path = folder / "web.prom"
            write_to_textfile(str(path), self.registry)
            path.chmod(0o644)
        except OSError:
            print("TriTrack metrics write failed", file=sys.stderr)

    def observe(self, route, method, status, seconds):
        with self.lock:
            self.latency.labels(route, method, str(status)).observe(seconds)
            self.publish()
