"""UTC time helpers shared by every script. All stored times are UTC strings."""
from __future__ import annotations

import datetime as dt
import re

_ISO = re.compile(r"(\d{4})-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})(?::(\d{2}))?(?:\.\d+)?Z?")


def now() -> dt.datetime:
    return dt.datetime.now(dt.UTC).replace(second=0, microsecond=0)


def fmt(t: dt.datetime) -> str:
    return t.astimezone(dt.UTC).strftime("%Y-%m-%dT%H:%MZ")


def fmt_s(t: dt.datetime) -> str:
    return t.astimezone(_UTC_39).strftime("%Y-%m-%dT%H:%M:%SZ")


_UTC_39 = dt.timezone.utc  # noqa: UP017 - dt.UTC needs Python 3.11; the board reads fmt_s from an older cron Python too


def parse_ts(ts: str) -> dt.datetime:
    m = _ISO.fullmatch(ts.strip())
    if not m:
        raise ValueError(f"bad timestamp {ts!r}")
    y, mo, d, h, mi = (int(m.group(i)) for i in range(1, 6))
    return dt.datetime(y, mo, d, h, mi, int(m.group(6) or 0), tzinfo=dt.UTC)


def parse_when(s: str | None, base: dt.datetime | None = None) -> str | None:
    """Accept now, +90m, +4h, +2d, HH:MM, YYYY-MM-DD or YYYY-MM-DDTHH:MM. Return a UTC string."""
    if s in (None, "", "-"):
        return None
    s = s.strip()
    n = base or now()
    if s == "now":
        return fmt(n)
    m = re.fullmatch(r"\+(\d+)([mhd])", s)
    if m:
        unit = {"m": "minutes", "h": "hours", "d": "days"}[m.group(2)]
        return fmt(n + dt.timedelta(**{unit: int(m.group(1))}))
    m = re.fullmatch(r"(\d{1,2}):(\d{2})Z?", s)
    if m and int(m.group(1)) < 24 and int(m.group(2)) < 60:
        return fmt(n.replace(hour=int(m.group(1)), minute=int(m.group(2))))
    m = re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", s)
    if m:
        try:
            dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            raise ValueError(f"bad time {s!r}") from None
        return f"{s}T00:00Z"
    try:
        return fmt(parse_ts(s))
    except ValueError:
        raise ValueError(f"bad time {s!r}: use now, +4h, +2d, HH:MM, YYYY-MM-DD or YYYY-MM-DDTHH:MM") from None


def age(ts: str | None, ref: dt.datetime | None = None) -> str:
    if not ts:
        return ""
    h = ((ref or now()) - parse_ts(ts)).total_seconds() / 3600
    if h < 1:
        return f"{max(0, h * 60):.0f} min"
    return f"{h:.0f} h" if h < 24 else f"{h / 24:.1f} d"
