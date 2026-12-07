"""Read a single bib from an explicitly permitted public result table."""
from html.parser import HTMLParser

from .public_http import PublicReader, validate


class ResultTable(HTMLParser):
    def __init__(self):
        super().__init__()
        self.rows = []
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        if tag == "table":
            self.rows.append(None)
        if tag == "tr":
            self.row = []
        if tag in ("th", "td") and self.row is not None:
            self.cell = []

    def handle_data(self, data):
        if self.cell is not None:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("th", "td") and self.cell is not None:
            self.row.append(" ".join("".join(self.cell).split()))
            self.cell = None
        if tag == "tr" and self.row is not None:
            self.rows.append(self.row)
            self.row = None


def import_result(url, bib, permitted, reader=None):
    if url not in permitted or validate(url).scheme != "https" or not bib:
        raise ValueError("지원하는 공식 공개 기록증 URL과 배번호를 확인하세요.")
    parser = ResultTable()
    try:
        parser.feed((reader or PublicReader())(url))
    except (OSError, TimeoutError) as exc:
        raise ValueError("공식 기록을 조회할 수 없습니다.") from exc
    labels = {"대회명":"name","회차":"edition","대회일":"date","종목":"course","배번호":"bib","넷타임":"net","건타임":"gun"}
    header = []
    matches = []
    for row in parser.rows:
        if row is None:
            header = []
        elif "배번호" in row and "넷타임" in row:
            header = [labels.get(cell) for cell in row]
        elif header and len(header) == len(row):
            values = {key:cell for key,cell in zip(header,row) if key}
            if values.get("bib") == bib:
                matches.append(values)
    if len(matches) != 1:
        raise ValueError("배번호에 해당하는 단일 기록을 찾지 못했습니다.")
    return dict(matches[0], url=url)
