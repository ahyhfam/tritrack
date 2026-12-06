"""Reviewed per-target sources, document formats and supplemental request budgets."""
from dataclasses import dataclass
import re
from typing import Callable
from urllib.parse import urlsplit

from .cherry_source import LIST, detail_number

SPORT = "https://sports.seoul.go.kr/main/"
SEOUL = SPORT + "SP03140000_user/program_view.do"
FESTIVAL = SPORT + "SP03150000_user/program_view.do"
NEWS = "https://news.seoul.go.kr/culture/archives/532281"
BOARD = "https://www.hangangmarathon.net/bbs.php?bid=tb_bbs1&mode=&no="
CLOSING = BOARD.replace("&no=", "&mode=view&no=&no=190")
PRODUCT = "https://runable.me/product/3804?comp=2955"
# 261206TT001U_FIX01: 190번 목록 표기 두 가지를 원문 그대로 비교해 빈 키의 위치와 중복 개수를 보존한다.
CLOSING_HREFS = {
    form
    for url in (CLOSING, BOARD + "&mode=view&no=190")
    for form in (url, "/bbs.php?" + urlsplit(url).query)
}


def yang_detail(url):
    return re.fullmatch(re.escape(CLOSING.rsplit("=", 1)[0]) + r"=[1-9]\d{0,7}", url) is not None


@dataclass(frozen=True)
class SourcePlan:
    primary: tuple
    layout: str
    kind: str
    urls: tuple
    limit: int
    detail: Callable[[str], object] | None = None


PLANS = {
    "경주벚꽃마라톤": SourcePlan(
        ('https://cherrymarathon.co.kr/info/index01.php', 'https://cherrymarathon.co.kr/community/index01.php'),
        "경주벚꽃마라톤", "notice", (), 3, detail_number),
    "쉬엄쉬엄 한강 3종 축제": SourcePlan(
        ('https://www.sium-sium.com/festival-overview', 'https://www.sium-sium.com/news'),
        "쉬엄쉬엄 한강 3종 축제", "festival", (NEWS, FESTIVAL), 2),
    "고양특례시하프마라톤": SourcePlan(
        ('https://www.goyangmarathon.com/index', 'https://www.goyangmarathon.com/44'),
        "고양특례시하프마라톤", "product", (PRODUCT,), 1),
    "서울하프마라톤": SourcePlan(
        ('https://www.seoulhalfmarathon.com/rally/info.html', 'https://board.chosun.com/nbrd/bbs/list.html?b_bbs_id=10006&branch=&pn=1'),
        "서울하프마라톤", "host", (SEOUL,), 1),
    "양평마라톤": SourcePlan(
        ('https://www.hangangmarathon.net/new_sub01/page01.php', 'https://www.hangangmarathon.net/new_sub02/page02.php'),
        "양평마라톤", "notice", (BOARD,), 4, yang_detail),
}

SOURCES = {name: plan.primary for name, plan in PLANS.items()}
