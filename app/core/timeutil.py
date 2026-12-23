"""Defensive timestamp parsing. Always returns timezone-aware UTC datetimes or None."""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone
from typing import Any

_APACHE = re.compile(r"^(\d{2})/([A-Za-z]{3})/(\d{4}):(\d{2}):(\d{2}):(\d{2})\s*([+-]\d{4})?$")
_MONTHS = {m: i for i, m in enumerate(
    ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"], 1)}
# Timestamps within this range are accepted as sane (guards against 0, 1970 or year-9999 junk).
_MIN = datetime(2000, 1, 1, tzinfo=timezone.utc)
_MAX = datetime(2100, 1, 1, tzinfo=timezone.utc)


def parse_timestamp(value: Any) -> datetime | None:
    """Parse ISO-8601, 'YYYY-MM-DD HH:MM:SS', Apache-style, or epoch seconds/millis.

    Naive timestamps are assumed to be UTC. Offsets are converted to UTC.
    """
    if value is None:
        return None
    dt: datetime | None = None
    try:
        if isinstance(value, datetime):
            dt = value
        elif isinstance(value, bool):
            return None
        elif isinstance(value, (int, float)):
            v = float(value)
            if v > 1e12:  # milliseconds
                v /= 1000.0
            dt = datetime.fromtimestamp(v, tz=timezone.utc)
        elif isinstance(value, str):
            s = value.strip()
            if not s:
                return None
            if re.fullmatch(r"-?\d+(\.\d+)?", s):
                return parse_timestamp(float(s))
            m = _APACHE.match(s)
            if m:
                d, mon, y, hh, mm, ss, tz = m.groups()
                base = datetime(int(y), _MONTHS[mon.title()], int(d), int(hh), int(mm), int(ss), tzinfo=timezone.utc)
                if tz:
                    sign = 1 if tz[0] == "+" else -1
                    off = timedelta(hours=int(tz[1:3]), minutes=int(tz[3:5])) * sign
                    base = base - off
                dt = base
            else:
                s = s.replace("Z", "+00:00").replace("z", "+00:00")
                s = re.sub(r"\s+UTC$", "+00:00", s)
                dt = datetime.fromisoformat(s)
        else:
            return None
    except (ValueError, OverflowError, OSError, KeyError):
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    dt = dt.astimezone(timezone.utc)
    if not (_MIN <= dt <= _MAX):
        return None
    return dt


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def iso(dt: datetime | None) -> str | None:
    return dt.isoformat().replace("+00:00", "Z") if dt else None
