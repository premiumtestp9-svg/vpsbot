import re
from datetime import datetime, timedelta, timezone

IST = timezone(timedelta(hours=5, minutes=30))


def money(x):
    return f"{float(x):g}"


def fmt_dt(dt):
    return dt.astimezone(IST).strftime("%d %b %Y, %I:%M %p IST")


def active(u):
    return bool(u and u["sub_until"] and u["sub_until"] > datetime.now(timezone.utc))


def parse_duration(s: str):
    """'3d', '12h', '1d12h' -> timedelta or None"""
    m = re.fullmatch(r"(?:(\d+)d)?(?:(\d+)h)?", s.strip().lower())
    if not m or not (m.group(1) or m.group(2)):
        return None
    return timedelta(days=int(m.group(1) or 0), hours=int(m.group(2) or 0))


def human(td: timedelta):
    d, h = td.days, td.seconds // 3600
    return " ".join(x for x in (f"{d}d" if d else "", f"{h}h" if h else "") if x)
