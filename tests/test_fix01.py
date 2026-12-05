import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tarfile

import pytest

from infra.monitoring import probe, storage


# 261205TT002C_FIX01: 해시 불일치·부분 대상·재이관이 기존 데이터를 건드리지 않는지 확인한다.
def test_offline_restore(tmp_path, monkeypatch):
    backup, data = tmp_path / "archive", tmp_path / "volumes"
    backup.mkdir()
    monkeypatch.setattr(storage, "DATA", data)
    monkeypatch.setattr(storage, "BACKUP", backup)
    owners = dict.fromkeys(storage.OWNERS, (os.getuid(), os.getgid()))
    monkeypatch.setattr(storage, "OWNERS", owners)
    manifest = []
    for name in owners:
        (data / name).mkdir(parents=True)
        source = tmp_path / name
        source.mkdir()
        if name == "grafana":
            with sqlite3.connect(source / "grafana.db") as db:
                db.execute("create table fixture(id)")
        else:
            key = "wal" if name == "prometheus" else "chunks"
            (source / key).mkdir()
            (source / key / "fixture").write_text("sample")
        path = backup / f"{name}.tar"
        with tarfile.open(path, "w") as archive:
            archive.add(source, arcname=".")
        manifest.append(f"{hashlib.sha256(path.read_bytes()).hexdigest()}  {path.name}\n")
    content = "".join(manifest).encode()
    (backup / "SHA256SUMS").write_bytes(content)
    digest = hashlib.sha256(content).hexdigest()
    with pytest.raises(ValueError, match="digest"):
        storage.restore("0" * 64)
    partial = data / "prometheus" / "partial"
    partial.touch()
    with pytest.raises(ValueError, match="empty"):
        storage.restore(digest)
    assert not list((data / "grafana").iterdir())
    partial.unlink()
    storage.restore(digest)
    storage.check()
    with pytest.raises(ValueError, match="empty"):
        storage.restore(digest)


# 261205TT002C_FIX01: 실제 서비스 지연과 타임아웃을 가상 시계로 구분한다.
def test_probe_delay_and_timeout(monkeypatch):
    clock = [0]
    monkeypatch.setattr(probe.time, "monotonic", lambda: clock[0])
    monkeypatch.setattr(probe.time, "sleep", lambda n: clock.__setitem__(0, clock[0] + n))
    monkeypatch.setattr(probe, "read", lambda url: json.dumps({"database": "ok" if clock[0] >= 4 else "starting"}))
    probe.wait("ready", "grafana", lambda: probe.ready("grafana"), timeout=8)
    assert clock[0] == 4
    with pytest.raises(SystemExit, match="ready loki: timeout"):
        probe.wait("ready", "loki", lambda: False, timeout=3)


# 261205TT002C_FIX01: 다른 실행의 로그 또는 과거 성공 메트릭을 거부한다.
def test_sample_identity(monkeypatch):
    sample = dict(run_id="abc", duration_seconds=.25, successes=1, failures=0, last_success_timestamp_seconds=123)
    record = {"message": "Batch finished", "extra": sample.copy()}
    def log_response(url):
        return json.dumps({"data": {"result": [{"values": [["123", json.dumps(record)]]}]}})
    monkeypatch.setattr(probe, "read", log_response)
    assert probe.loki(sample)
    record["extra"]["run_id"] = "older"
    assert not probe.loki(sample)
    metrics = dict(success_count=1, failure_count=0, duration_seconds=.25, last_success_timestamp_seconds=123)
    def metrics_response(url):
        return json.dumps({"data": {"result": [
            {"metric": {"__name__": "tritrack_batch_" + n}, "value": [123, str(v)]} for n, v in metrics.items()
        ]}})
    monkeypatch.setattr(probe, "read", metrics_response)
    assert probe.prometheus(sample)
    metrics["last_success_timestamp_seconds"] = 122
    assert not probe.prometheus(sample)


# 261205TT002C_FIX01: 공통 배포 진입점에서 실패 단계, 샘플 횟수와 성공 SHA 중복 방지를 검증한다.
@pytest.mark.parametrize(("failure", "count"), [("ready grafana", 0), ("verify loki", 1), ("verify prometheus", 1), ("", 1)])
def test_deploy_entry(tmp_path, failure, count):
    repo = tmp_path / "repo"
    repo.mkdir()
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()
    git("init", "-q")
    (repo / "fixture").touch()
    git("add", "fixture")
    git("-c", "user.name=Fixture", "-c", "user.email=test@example.invalid", "commit", "-qm", "fixture")
    sha = git("rev-parse", "HEAD")
    git("update-ref", "refs/remotes/origin/main", sha)
    state = tmp_path / ".tritrack-deploy"
    state.mkdir()
    (state / "mode").write_text("jenkins")
    (state / "migration.done").write_text("a" * 64)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    commands = {
        "uname": 'case "$1" in -s) echo Darwin;; -m) echo arm64;; esac',
        "python3.12": 'mkdir -p .venv/bin; ln -s "$MOCK_PY" .venv/bin/python',
        "python-mock": 'if [ "$2" = src.main ]; then echo sample >> "$TRACE"; fi',
        "docker": 'echo "$*" >> "$TRACE"; if [ -n "$FAIL" ]; then case "$*" in *"$FAIL") exit 1;; esac; fi',
    }
    for name, body in commands.items():
        path = bin_dir / name
        path.write_text("#!/bin/sh\n" + body + "\n")
        path.chmod(0o755)
    trace = tmp_path / "trace"
    env = dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}", HOME=str(tmp_path),
               MOCK_PY=str(bin_dir / "python-mock"), FAIL=failure, TRACE=str(trace))
    script = Path(__file__).resolve().parents[1] / "scripts/deploy.sh"
    for _ in range(2):
        run = subprocess.run([script, "jenkins"], cwd=repo, env=env, capture_output=True)
        assert (run.returncode == 0) == (not failure), run.stderr
    assert trace.read_text().splitlines().count("sample") == count
    assert sum(" up -d " in line for line in trace.read_text().splitlines()) == 1
    assert (state / f"done-{sha}").exists() == (not failure)
    if failure:
        assert (state / "pending").read_text().strip() == f"{sha} {failure}"


# 261205TT002C_FIX01: 기본 계획과 중단된 이관은 Docker 호출 전에 종료되어야 한다.
def test_migration_entry(tmp_path):
    script = Path(__file__).resolve().parents[1] / "scripts/migrate_monitoring.sh"
    docker = tmp_path / "docker"
    docker.write_text('#!/bin/sh\ntouch "$HOME/docker-called"\nexit 99\n')
    docker.chmod(0o755)
    env = dict(os.environ, HOME=str(tmp_path), PATH=f"{tmp_path}:{os.environ['PATH']}")
    subprocess.run([script], env=env, check=True)
    state = tmp_path / ".tritrack-deploy"
    assert not state.exists()
    state.mkdir()
    cmd = [script, "--apply", str(tmp_path), "0" * 64]
    for marker in ("pending", "migration.pending", "migration.done"):
        (state / marker).touch()
        assert subprocess.run(cmd, env=env).returncode != 0
        assert not (state / "lock").exists()
        (state / marker).unlink()
    (state / "lock").mkdir()
    assert subprocess.run(cmd, env=env).returncode != 0
    assert (state / "lock").is_dir()
    assert not (tmp_path / "docker-called").exists()
