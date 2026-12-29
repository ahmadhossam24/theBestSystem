"""Calendar windows are business-time boundaries, not 60 rolling days."""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

CAIRO = ZoneInfo("Africa/Cairo")
UTC = timezone.utc


def cairo_window(now):
    """Inclusive start of previous month, exclusive start of next month, both UTC."""
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("An aware timestamp is required.")
    local = now.astimezone(CAIRO)
    month_index = local.year * 12 + local.month - 1
    def start(index):
        year, month0 = divmod(index, 12)
        return datetime(year, month0 + 1, 1, tzinfo=CAIRO).astimezone(UTC)
    return start(month_index - 1), start(month_index + 1)


def in_window(timestamp, window):
    if timestamp is None:
        return False
    if timestamp.tzinfo is None or timestamp.utcoffset() is None:
        raise ValueError("An aware timestamp is required.")
    return window[0] <= timestamp < window[1]


def active_trash(trash_at, previous_entered_at, window):
    return in_window(trash_at, window) and in_window(previous_entered_at, window)
