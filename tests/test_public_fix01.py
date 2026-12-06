"""Offline excerpts of the official guide and co-organizer's programme."""
import pytest

from src.tritrack_public import SEOUL, SOURCES, public_snapshot

NAME = "서울하프마라톤"
GUIDE, NOTICE = SOURCES[NAME]
GUIDE_BODY = """<a href="/archive">2025 서울하프마라톤</a><h2>대회요강</h2><dl><dt>대회일시</dt><dd>2026년 4월 26일(일) 07시 30분</dd>
<dt>참가부문</dt><dd>Half (21.0975km) · 10km</dd><dt>출발장소</dt><dd>광화문광장</dd>
<dt>주 최</dt><dd>조선일보, 서울특별시, 서울특별시체육회</dd></dl>"""
HOST_BODY = """<table><tr><th>대회명</th><td>2026 서울하프마라톤</td></tr>
<tr><th>일 시</th><td>2026년 4월 26일(일) 오전 7시 30분</td></tr>
<tr><th>대회종목</th><td>하프(21.0975km)코스 / 10km코스</td></tr>
<tr><th>집결장소</th><td>광화문광장</td></tr><tr><th>모집방법</th>
<td>홈페이지 접수(<a href="https://www.seoulhalfmarathon.com/">seoulhalfmarathon.com</a>)</td></tr></table>"""


@pytest.mark.parametrize(("host","notice","edition"), [
    (HOST_BODY, "2025 서울하프마라톤 추가접수", 2026),
    (HOST_BODY.replace("26일","27일"), "2026 서울하프마라톤", None),
    (HOST_BODY, "2027 서울하프마라톤 접수", None),
    (HOST_BODY.replace("www.seoulhalfmarathon.com/", "other.invalid/"), "일정 안내", None),
])
def test_seoul_official_context(host,notice,edition):
    pages = {GUIDE: GUIDE_BODY, NOTICE: notice, SEOUL: host}
    assert public_snapshot(NAME, True, pages.__getitem__)[0] == edition


def test_yang_reviewed_post_in_board_row():
    from src.tritrack_public import BOARD, CLOSING, yang_notices, Sources
    title = "참가신청은 4월 30일 까지 선착순 4천명 진행됩니다."
    # Public row text and reviewed destination; the callback is a synthetic representation.
    listing = f"""<table><tr><td>공지</td><td><a href="#" onclick="view('190');">{title}</a></td>
        <td>사무국</td><td>26-04-10</td></tr></table>"""
    detail = f"제28회 양평이봉주마라톤대회 {title}"
    pages = {BOARD:listing, CLOSING:detail}
    sources = Sources(pages.__getitem__)
    rows = {"하프코스": {}}
    evidence = {}
    yang_notices(sources,28,rows,"",evidence)
    assert rows["하프코스"] == {"general_close_text":"4월 30일"}
    assert evidence == {"general_close_text": CLOSING}


@pytest.mark.parametrize("attrs", [
    """href="https://other.invalid/bbs.php?no=190" onclick="view(190)" """,
    """href="#" onclick="view(190);other()" """,
    """href="?bid=other&amp;mode=view&amp;no=190" """,
    """href="#" onclick="view(191)" """,
])
def test_yang_reject_unreviewed_locations(attrs):
    from src.tritrack_public import BOARD, Sources, YangBoardPage, yang_notices
    pages = {BOARD: f'<a {attrs}>{YangBoardPage.closing_title}</a>'}
    rows = {"하프코스": {}}
    yang_notices(Sources(pages.__getitem__),28,rows,"",{})
    assert rows == {"하프코스": {}}


@pytest.mark.parametrize("href", [
    "/bbs.php?bid=tb_bbs1&mode=&no=&mode=view&no=191",
    "/bbs.php?bid=tb_bbs2&mode=&no=&mode=view&no=190",
    "https://other.invalid/bbs.php?bid=tb_bbs1&mode=&no=&mode=view&no=190",
    "/bbs.php?bid=tb_bbs1&mode=&no=&mode=view&no=190&no=190",
    "/bbs.php?bid=tb_bbs1&mode=&no=&mode=view&no=190&extra=",
    "/bbs.php?bid=tb_bbs1&no=&mode=&mode=view&no=190",
])
def test_yang_190_rejects_other_forms(href):
    from src.tritrack_public import BOARD, Sources, YangBoardPage, yang_notices

    pages = {BOARD: f'<a href="{href}">{YangBoardPage.closing_title}</a>'}
    sources = Sources(pages.__getitem__)
    rows = {"하프코스": {}}
    yang_notices(sources, 28, rows, "", {})
    assert list(sources.results) == [BOARD]
    assert rows == {"하프코스": {}}


def test_yang_two_listings_one_approved_get():
    from src.tritrack_public import BOARD, CLOSING, Sources, YangBoardPage, yang_notices

    title = YangBoardPage.closing_title
    actual = "/bbs.php?bid=tb_bbs1&amp;mode=&amp;no=&amp;mode=view&amp;no=190"
    pages = {BOARD: f'<a href="{actual}">{title}</a><a href="{CLOSING}">{title}</a>',
             CLOSING: f"제28회 양평이봉주마라톤대회 {title}"}
    calls = []
    def read(url):
        calls.append(url)
        return pages[url]
    rows, evidence = {"하프코스": {}}, {}
    yang_notices(Sources(read), 28, rows, "", evidence)
    assert calls == [BOARD, CLOSING]
    assert rows == {"하프코스": {"general_close_text": "4월 30일"}}
    assert evidence == {"general_close_text": CLOSING}
