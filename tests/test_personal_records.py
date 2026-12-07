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
