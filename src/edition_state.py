from datetime import date, datetime
from .cherry_source import KST


def past_day(values, now=None):
    days = set()
    for value in filter(None, values):
        stamp = datetime.fromisoformat(value)
        days.add(
            stamp.astimezone(KST).date() if stamp.tzinfo else date.fromisoformat(value)
        )
    return bool(days) and max(days) < (now or datetime.now(KST)).date()
