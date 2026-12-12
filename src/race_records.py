"""Private records for the loopback web application."""
import base64
from contextlib import closing, contextmanager
from datetime import date
from io import BytesIO
import json
import re
import secrets
import os
import sqlite3
import hmac
import hashlib
from urllib.parse import urlsplit

from PIL import Image, ImageOps, UnidentifiedImageError


def validate_record(data):
    record = {}
    if data.get("target") is not None:
        if type(data["target"]) is not int or data["target"] < 1:
            raise ValueError("등록 대회를 확인하세요.")
        record["target"] = data["target"]
    for field in ("name", "edition", "course", "date", "bib", "net", "gun", "url", "memo"):
        value = data.get(field, "")
        if not isinstance(value, str) or len(value) > 2048:
            raise ValueError("입력 값을 확인하세요.")
        record[field] = value if field == "memo" else value.strip()
    if not record["name"] or not record["course"]:
        raise ValueError("대회명과 종목을 입력하세요.")
    date.fromisoformat(record["date"])
    for key in ("net", "gun"):
        if key == "gun" and not record[key]:
            continue
        if not re.fullmatch(r"\d{1,3}:[0-5]\d:[0-5]\d", record[key]) or not any(c in "123456789" for c in record[key]):
            raise ValueError("기록은 시:분:초 형식으로 입력하세요.")
    if record["url"]:
        url = urlsplit(record["url"])
        if url.scheme != "https" or not url.hostname or url.username or url.password:
            raise ValueError("공식 HTTPS 주소를 입력하세요.")
    if len(record["memo"].encode()) > 300:
        raise ValueError("메모는 UTF-8 300바이트까지 입력할 수 있습니다.")
    photos = data.get("photos", [])
    if not isinstance(photos, list) or len(photos) > 5:
        raise ValueError("사진은 최대 5장입니다.")
    certificate = data.get("certificate")
    # 261207TT003U_FIX03: 서버 검증 실패도 원본 선택 순서의 일반 사진 번호로 표시한다.
    cleaned = []
    for position, photo in enumerate(photos, 1):
        try:
            cleaned.append(clean_image(photo))
        except ValueError as exc:
            raise ValueError(f"사진 {position}: {exc}") from exc
    return record, cleaned, clean_image(certificate) if certificate is not None else None


# 261207TT002C_FIX04: 기록증과 일반 사진에 동일한 한도와 메타데이터 제거를 적용한다.
def clean_image(photo):
    if not isinstance(photo, str):
        raise ValueError("이미지 파일을 확인하세요.")
    raw = base64.b64decode(photo, validate=True)
    if len(raw) > 2 * 1024 * 1024:
        raise ValueError("사진 한 장은 최대 2MiB입니다.")
    try:
        with Image.open(BytesIO(raw)) as image:
            # 261207TT003U_FIX03: 전송 형식 오류와 실제 화소 초과를 구분하고 기존 한도를 적용한다.
            if image.format not in ("PNG", "JPEG"):
                raise ValueError("미지원 이미지 형식입니다. 표준 JPEG 또는 PNG를 선택하세요.")
            if image.width * image.height > 12000000:
                raise ValueError("JPEG/PNG, 최대 1200만 화소까지 지원합니다.")
            image.load()
            # Re-encode pixel data only, dropping uploaded location/EXIF metadata.
            output = BytesIO()
            ImageOps.exif_transpose(image).convert("RGB").save(output, "JPEG", quality=85)
            return output.getvalue()
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("이미지를 확인하세요.") from exc


class RecordConflict(ValueError):
    pass


class Records:
    def __init__(self, manager):
        self.manager = manager
        self.secret = secrets.token_bytes(32)

    def connect(self):
        path = self.manager.path.with_name(self.manager.path.name + ".records.sqlite")
        os.close(os.open(path, os.O_CREAT | os.O_WRONLY, 0o600))
        db = sqlite3.connect(path)
        # A personal database must never initialize tables in an unrelated existing store.
        identity = 0x54545243
        if db.execute("PRAGMA application_id").fetchone()[0] == identity:
            # 261207TT002C_FIX04: 기존 개인 DB에는 기록증 테이블만 추가한다.
            db.execute("CREATE TABLE IF NOT EXISTS personal_certificate(record TEXT PRIMARY KEY, data BLOB NOT NULL)")
            return db
        with db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("PRAGMA application_id").fetchone()[0]
            if current != identity:
                if current or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                    db.rollback()
                    raise ValueError("개인 기록 전용 DB 경로를 확인하세요.")
                db.execute(f"PRAGMA application_id={identity}")
            db.execute("CREATE TABLE IF NOT EXISTS personal_application(target INTEGER, edition INTEGER, guide TEXT, notice TEXT, PRIMARY KEY(target,edition,guide,notice))")
            db.execute("CREATE TABLE IF NOT EXISTS personal_record(id TEXT PRIMARY KEY, payload TEXT NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS personal_certificate(record TEXT PRIMARY KEY, data BLOB NOT NULL)")
            db.execute("CREATE TABLE IF NOT EXISTS personal_photo(record TEXT, position INTEGER, data BLOB, PRIMARY KEY(record,position))")

        return db

    @contextmanager
    def reader(self):
        path = self.manager.path.with_name(self.manager.path.name + ".records.sqlite")
        if not path.exists():
            yield None
            return
        with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            if db.execute("PRAGMA application_id").fetchone()[0] != 0x54545243:
                raise ValueError("개인 기록 전용 DB 경로를 확인하세요.")
            yield db

    def ticket(self, data, key):
        raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode()
        return hmac.new(self.secret, key.encode() + raw, hashlib.sha256).hexdigest()

    def preview(self, data):
        record, _, _ = validate_record(data)
        key = secrets.token_hex(16)
        return dict(record=record, key=key, ticket=self.ticket(data, key))

    def applied(self):
        with self.reader() as db:
            if db is None:
                return set()
            return set(map(tuple, db.execute("SELECT target,edition,guide,notice FROM personal_application")))

    def application(self, data):
        if type(data["applied"]) is not bool or type(data["edition"]) is not int or not data["edition"]:
            raise ValueError("회차와 신청 여부를 확인하세요.")
        key = (data["id"], data["edition"], data["guide"], data["notice"])
        with closing(self.connect()) as db, db:
            if data["applied"]:
                db.execute("INSERT OR IGNORE INTO personal_application VALUES(?,?,?,?)", key)
            else:
                db.execute("DELETE FROM personal_application WHERE target=? AND edition=? AND guide=? AND notice=?", key)
        return data["applied"]

    def save(self, submission):
        data, key, ticket = submission["data"], submission["key"], submission["ticket"]
        if not re.fullmatch("[0-9a-f]{32}", key) or not hmac.compare_digest(self.ticket(data,key), ticket):
            raise ValueError("입력값을 다시 미리보기 하세요.")
        record, photos, certificate = validate_record(data)
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            self.check_deleted(db, key)
            if not db.execute("INSERT OR IGNORE INTO personal_record VALUES(?,?)", (key, json.dumps(record))).rowcount:
                return key
            if certificate is not None:
                db.execute("INSERT INTO personal_certificate VALUES(?,?)", (key,certificate))
            db.executemany("INSERT INTO personal_photo VALUES(?,?,?)", ((key,i,p) for i,p in enumerate(photos)))
        return key

    @staticmethod
    def check_deleted(db, key):
        db.execute("CREATE TABLE IF NOT EXISTS deleted_record(id TEXT PRIMARY KEY)")
        if db.execute("SELECT 1 FROM deleted_record WHERE id=?", (key,)).fetchone():
            raise RecordConflict("삭제된 기록입니다. 목록을 다시 불러오세요.")

    def change(self, data, *, delete=False):
        key, revision = data["id"], data["revision"]
        if not re.fullmatch("[0-9a-f]{32}", key) or type(revision) is not int:
            raise ValueError("기록 식별자를 확인하세요.")
        if not delete:
            draft = data["data"]
            record, photos, certificate = validate_record(draft)
            keep = data["keepPhotos"]
            if (not isinstance(keep, list) or len(keep) + len(photos) > 5
                    or any(type(i) is not int or i < 0 for i in keep) or len(set(keep)) != len(keep)):
                raise ValueError("사진 선택을 확인하세요.")
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT payload FROM personal_record WHERE id=?", (key,)).fetchone()
            old = json.loads(row[0]) if row else {}
            if not row or old.get("revision", 0) != revision:
                raise RecordConflict("기록이 변경되었거나 삭제되었습니다. 목록에서 다시 불러오세요.")
            if delete:
                self.check_deleted(db, key)
                db.execute("INSERT INTO deleted_record VALUES(?)", (key,))
                db.execute("DELETE FROM personal_certificate WHERE record=?", (key,))
                db.execute("DELETE FROM personal_photo WHERE record=?", (key,))
                db.execute("DELETE FROM personal_record WHERE id=?", (key,))
                return key
            record.pop("target", None)
            if "target" in old:
                record["target"] = old["target"]
            record["revision"] = revision + 1
            db.execute("UPDATE personal_record SET payload=? WHERE id=?", (json.dumps(record), key))
            if "certificate" in draft:
                db.execute("DELETE FROM personal_certificate WHERE record=?", (key,))
                if certificate is not None:
                    db.execute("INSERT INTO personal_certificate VALUES(?,?)", (key, certificate))
            positions = [i for i, in db.execute("SELECT position FROM personal_photo WHERE record=? ORDER BY position", (key,))]
            if any(i not in positions for i in keep):
                raise ValueError("기존 사진을 확인하세요.")
            if keep != positions or photos:
                retained = [db.execute("SELECT data FROM personal_photo WHERE record=? AND position=?", (key, i)).fetchone()[0] for i in keep]
                db.execute("DELETE FROM personal_photo WHERE record=?", (key,))
                db.executemany("INSERT INTO personal_photo VALUES(?,?,?)", ((key,i,p) for i,p in enumerate(retained + photos)))
        return key

    def list(self):
        with self.reader() as db:
            if db is None:
                return []
            has_cert = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='personal_certificate'").fetchone()
            certificate = "EXISTS(SELECT 1 FROM personal_certificate c WHERE c.record=r.id)" if has_cert else "0"
            rows = db.execute(f"""SELECT r.id,r.payload,count(p.position), {certificate} FROM personal_record r
                LEFT JOIN personal_photo p ON p.record=r.id GROUP BY r.id ORDER BY json_extract(r.payload,'$.date') DESC,r.rowid DESC""")
            return [dict({"revision": 0, **json.loads(payload)}, id=key, certificate=f"/record-certificate/{key}" if cert else None, photos=[f"/record-photo/{key}/{i}" for i in range(count)]) for key,payload,count,cert in rows]

    def certificate(self, key):
        with self.reader() as db:
            if db is None or not db.execute("SELECT 1 FROM sqlite_master WHERE name='personal_certificate'").fetchone():
                return None
            return db.execute("SELECT data FROM personal_certificate WHERE record=?", (key,)).fetchone()

    def photo(self, key, position):
        with self.reader() as db:
            if db is None:
                return None
            return db.execute("SELECT data FROM personal_photo WHERE record=? AND position=?", (key,position)).fetchone()
