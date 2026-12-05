"""Offline restore helper. Docker mounts the three destination volumes under /data."""
import hashlib
import os
import re
import sqlite3
import sys
import tarfile
from pathlib import Path

DATA = Path("/data")
BACKUP = Path("/backup")
OWNERS = {"grafana": (472, 0), "loki": (10001, 10001), "prometheus": (65534, 65534)}
MARKER = ".tritrack-fix01"


# 261205TT002C_FIX01: 세 볼륨 모두 같은 검증된 백업 세트에서 복구되었는지 확인한다.
def check(expected=None):
    markers = [(DATA / name / MARKER).read_text().strip() for name in OWNERS]
    if len(set(markers)) != 1 or not re.fullmatch("[a-f0-9]{64}", markers[0]):
        raise ValueError("missing or inconsistent migration markers")
    if expected is not None and markers[0] != expected:
        raise ValueError("volume markers differ from the host migration record")


# 261205TT002C_FIX01: 승인된 목록의 해시와 안전한 일반 파일 아카이브만 허용한다.
def validate(digest):
    manifest = (BACKUP / "SHA256SUMS").read_bytes()
    if hashlib.sha256(manifest).hexdigest() != digest:
        raise ValueError("manifest digest mismatch")
    lines = manifest.decode().splitlines()
    if len(lines) != len(OWNERS):
        raise ValueError("expected three archives")
    for name in OWNERS:
        path = BACKUP / f"{name}.tar"
        with path.open("rb") as stream:
            expected = hashlib.file_digest(stream, "sha256").hexdigest()
        if f"{expected}  {path.name}" not in lines:
            raise ValueError(f"{name}: checksum mismatch")
        with tarfile.open(path) as archive:
            files = set()
            seen = set()
            for entry in archive:
                key = Path(entry.name)
                if (key.is_absolute() or ".." in key.parts or key in seen
                        or not (entry.isdir() or entry.isreg()) or MARKER in key.parts):
                    raise ValueError(f"{name}: unsafe or duplicate archive entry")
                seen.add(key)
                if entry.isfile() and entry.size:
                    files.add(key)
            roots = {path.parts[0] for path in files}
            layout_ok = {
                "grafana": Path("grafana.db") in files,
                "loki": bool(roots & {"chunks", "wal", "tsdb-shipper-active"}),
                "prometheus": "wal" in roots or any(path.name == "meta.json" for path in files),
            }
            if not layout_ok[name]:
                raise ValueError(f"{name}: missing data")


# 261205TT002C_FIX01: 모든 대상을 먼저 검사하고 서비스 UID로 복원한 뒤에만 표식을 쓴다.
def restore(digest):
    validate(digest)
    for name in OWNERS:
        if any((DATA / name).iterdir()):
            raise ValueError(f"{name}: destination must be empty")
    for name, (uid, gid) in OWNERS.items():
        root = DATA / name
        with tarfile.open(BACKUP / f"{name}.tar") as archive:
            def member_filter(entry, destination):
                safe = tarfile.data_filter(entry, destination)
                return safe.replace(uid=uid, gid=gid, uname=None, gname=None)
            archive.extractall(root, filter=member_filter, numeric_owner=True)
        os.chown(root, uid, gid)
        if name == "grafana":
            with sqlite3.connect(f"file:{root}/grafana.db?mode=ro", uri=True) as db:
                if db.execute("pragma integrity_check").fetchall() != [("ok",)]:
                    raise ValueError("grafana: database integrity check failed")
    for name in OWNERS:
        with (DATA / name / MARKER).open("x") as marker:
            marker.write(digest + "\n")
    check()


if __name__ == "__main__":
    if sys.argv[1:2] == ["check"] and len(sys.argv) in (2, 3):
        check(*sys.argv[2:])
    elif len(sys.argv) == 3 and sys.argv[1] == "restore":
        restore(sys.argv[2])
    else:
        sys.exit("expected check or restore MANIFEST_SHA256")
