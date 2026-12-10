"""Korean Slack message layout and confirmed registration comparisons."""

from datetime import date
from html import escape
from .cherry_source import KST
from .race_fields import gaps, instant
from .registration_dates import assessment


def display(value, weekday=False, seconds=False):
    if not value:
        return "미확인"
    stamp = instant(value)
    try:
        day = stamp.astimezone(KST).date() if stamp else date.fromisoformat(value)
    except (TypeError, ValueError):
        return "확인 필요"
    result = f"{day.year}년 {day.month}월 {day.day}일"
    if weekday:
        return result + " " + "월화수목금토일"[day.weekday()] + "요일"
    if stamp:
        return result + stamp.astimezone(KST).strftime(
            " %H:%M:%S" if seconds else " %H:%M"
        )
    return result


def windows(rows):
    periods = {}
    for course, row in rows.items():
        # 261208TT001U_FIX03: 공통 기간과 종목별 기간을 구분하고 한쪽만 공개된 날짜도 비교한다.
        if row.get("core_guide"):
            if course=="공통" or row.get("start") or row.get("close"):
                periods[course] = tuple(row.get(k) if not row.get("field_status",{}).get(k) else None for k in ("start","close"))
            continue
        invalid = gaps(1, {course: row}).get(course, set()) | set(
            row.get("field_status", {})
        )
        start, end = instant(row.get("start")), instant(row.get("close"))
        if start and end and start > end:
            invalid.update(("start", "close"))
        if row.get("registration_dates") and assessment(row):
            periods[course] = (None, None)
        elif row.get("registration_dates"):
            for period in row["registration_dates"]:
                label = (
                    course
                    if len(row["registration_dates"]) == 1
                    else f"{course} {period['phase']} {period['audience']}"
                )
                periods[label] = tuple(
                    (
                        (row.get(k) if instant(row.get(k)) else period[k])
                        if k not in invalid
                        else None
                    )
                    for k in ("start", "close")
                )
        else:
            periods[course] = tuple(
                row.get(k) if k not in invalid and instant(row.get(k)) else None
                for k in ("start", "close")
            )
    return periods


def period_line(course, period):
    return (
        "- "
        + course
        + " : "
        + " ~ ".join(display(v) if v else "확인 필요" for v in period)
    )


def sections(title, fields):
    return (
        "[TriTrack] "
        + title
        + "\n\n"
        + "\n\n".join("[" + k + "]\n" + v for k, v in fields)
    )


def render(event):
    if "실패사유" in event:
        return sections("대회 등록 실패", [("대회명", escape(event["대회"])), ("실패사유", escape(event["실패사유"]))])
    if "오류" in event["title"]:
        return "\n\n".join(
            sections(
                "배치 오류",
                [
                    ("발생시각", display(f.get("발생시각"), seconds=True)),
                    ("대회명", escape(f.get("대회", "전체 배치"))),
                    ("단계", escape(f["단계"])),
                    ("유형", escape(f.get("유형", "이전 실행 미완료"))),
                    ("실행ID", escape(f["실행ID"])),
                ],
            )
            for f in event.get("실패", [event])
        )
    if "대회" not in event:
        return escape(event["title"])
    source = event.get("원문", {}) or {"공식 홈페이지": event["출처"]}
    links = "\n".join(
        "<" + escape(url, quote=False) + "|" + escape(label) + ">"
        for label, url in source.items()
        if url.startswith(("https://", "http://"))
        and not any(c in url for c in "<>|\n")
    )
    fields = [("대회명", escape(event["대회"]))]
    if "변경" in event:
        fields.extend(
            (k, escape(event.get(k, event["변경"])))
            for k in ("변경내용", "변경전", "변경후")
        )
        title = "대회 변경 안내"
    else:
        fields.extend(
            [
                ("대회일자", display(event["대회일"], weekday=True)),
                ("접수기간", escape("\n".join(event["접수일정"]))),
                ("접수방식", escape(event.get("접수방식", "미확인"))),
            ]
        )
        title = "대회 최초 등록"
    return sections(title, fields + [("출처", links)])
