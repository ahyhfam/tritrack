import base64
from io import BytesIO
from types import SimpleNamespace

from PIL import Image
import pytest

from src.race_certificate import import_result
from src.race_records import Records, validate_record


def draft():
    return dict(name="합성 대회",date="2026-12-13",course="10K",net="00:52:10",memo="가"*100)


def pixel():
    image = BytesIO()
    Image.new("RGB", (20, 10), "#9876ab").save(image, "PNG")
    return base64.b64encode(image.getvalue()).decode()


@pytest.mark.parametrize("count",[0,1,5])
def test_confirmed_private_save(tmp_path,count):
    records = Records(SimpleNamespace(path=tmp_path/"registry"))
    data = dict(draft(), photos=[pixel()]*count)
    preview = records.preview(data)
    assert not records.list() and preview["record"]["gun"] == ""
    submit = dict(key=preview["key"], ticket=preview["ticket"], data=data)
    with pytest.raises(ValueError):
        records.save(dict(submit,data=dict(data,net="01:02:03")))
    key = records.save(submit)
    assert records.save(submit) == key
    record, = records.list()
    assert record["memo"] == data["memo"] and len(record["photos"]) == count and not record["gun"]
    if count:
        assert records.photo(key,0)[0].startswith(b"\xff\xd8")
    assert (tmp_path/"registry.records.sqlite").stat().st_mode & 0o077 == 0


@pytest.mark.parametrize("bad",[dict(memo="가"*100+"a"),dict(photos=[pixel()]*6),dict(photos=["YQ=="]),dict(net="00:60:00")])
def test_invalid(bad):
    with pytest.raises(ValueError):
        validate_record(dict(draft(),**bad))


def test_import_one_public_result():
    url = "https://example.org/official"
    table = "<table><tr><th>배번호</th><th>넷타임</th></tr><tr><td>001</td><td>00:52:10</td></tr></table>"
    assert import_result(url,"001",[url],lambda _:table) == dict(bib="001",net="00:52:10",url=url)
    with pytest.raises(ValueError):
        import_result(url,"001",[],lambda _:pytest.fail())
    with pytest.raises(ValueError):
        import_result(url,"001",[url],lambda _:table+table)


# 261207TT002C_FIX04: 과거 DB 원문 보존, 별도 BLOB, 실제 이미지 검증과 익명화 경계를 확인한다.
def test_certificate_migration_and_metadata(tmp_path):
    import sqlite3
    from contextlib import closing

    manager = SimpleNamespace(path=tmp_path/"registry")
    records = Records(manager)
    legacy = dict(draft(), photos=[pixel()])
    old = records.preview(legacy)
    old_id = records.save(dict(old,data=legacy))
    db_path = tmp_path/"registry.records.sqlite"
    with closing(sqlite3.connect(db_path)) as db, db:
        db.execute("DROP TABLE personal_certificate")
        payload = db.execute("SELECT payload FROM personal_record").fetchone()
        photo = db.execute("SELECT data FROM personal_photo").fetchone()
    assert Records(manager).list()[0]["certificate"] is None

    source = BytesIO()
    metadata = Image.Exif()
    metadata[315] = "SYNTHETIC"
    metadata[274] = 6
    Image.new("RGB",(14,9)).save(source,"JPEG",exif=metadata)
    data = dict(draft(),certificate=base64.b64encode(source.getvalue()).decode(),photos=[pixel()]*5)
    ticket = records.preview(data)
    key = records.save(dict(ticket,data=data))
    assert records.save(dict(ticket,data=data)) == key
    with Image.open(BytesIO(records.certificate(key)[0])) as stored:
        assert stored.size==(9,14) and not stored.getexif()
    with closing(sqlite3.connect(db_path)) as db:
        assert db.execute("SELECT payload FROM personal_record WHERE id=?",(old_id,)).fetchone()==payload
        assert db.execute("SELECT data FROM personal_photo WHERE record=?",(old_id,)).fetchone()==photo
    assert len(next(r for r in records.list() if r["id"]==key)["photos"])==5


def test_certificate_image_limits():
    for content in (b"%PDF-1.4", b"x"*(2097152+1)):
        with pytest.raises(ValueError):
            validate_record(dict(draft(),certificate=base64.b64encode(content).decode()))
    image = BytesIO()
    Image.new("1",(4001,3000)).save(image,"PNG")
    with pytest.raises(ValueError,match="1200만"):
        validate_record(dict(draft(),certificate=base64.b64encode(image.getvalue()).decode()))


def test_max_images_via_private_http(tmp_path,monkeypatch):
    import json
    from http.client import HTTPConnection
    from http.server import ThreadingHTTPServer
    from threading import Thread
    from PIL.PngImagePlugin import PngInfo
    from src.race_manager import Manager
    from src.race_web import handler

    monkeypatch.setenv("TRITRACK_TELEMETRY_DIR",str(tmp_path/"logs"))
    def png(padding):
        info=PngInfo()
        info.add(b"tEXt",b"fixture\0"+b"x"*padding)
        stream=BytesIO()
        Image.new("RGB",(8,4)).save(stream,"PNG",pnginfo=info)
        return stream.getvalue()
    image=png(2097152-len(png(0)))
    assert len(image)==2097152
    encoded=base64.b64encode(image).decode()
    data=dict(draft(),photos=[encoded]*5,certificate=encoded)
    with ThreadingHTTPServer(("127.0.0.1",0),handler(Manager(tmp_path/"registry"))) as server:
        thread=Thread(target=server.serve_forever,daemon=True)
        thread.start()
        def post(route,payload):
            conn=HTTPConnection("127.0.0.1",server.server_port)
            try:
                conn.request("POST",route,json.dumps(payload),{"Content-Type":"application/json"})
                res=conn.getresponse()
                return res.status,json.loads(res.read())
            finally:
                conn.close()
        try:
            status,preview=post("/api/record-preview",data)
            assert status==200
            ticket=preview["result"]
            status,_=post("/api/record-save",dict(data=data,key=ticket["key"],ticket=ticket["ticket"]))
            assert status==200
            assert post("/api/application",{"padding":"x"*65536})[0]==400
        finally:
            server.shutdown()
