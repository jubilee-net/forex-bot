"""Trading sessions and weekend protection, DST-aware through IANA time zones."""
from __future__ import annotations

from datetime import datetime, time
from zoneinfo import ZoneInfo

LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")


def _parse(text: str) -> time:
    return time.fromisoformat(text.strip())


def _within(local: datetime, window: str) -> bool:
    start, end = (_parse(x) for x in window.split("-"))
    return start <= local.time() < end


def market_open(now: datetime, settings) -> bool:
    """False at weekends and configured holidays (New York time). Holidays are NOT auto-detected."""
    ny = now.astimezone(NEW_YORK)
    if ny.date() in settings.blocked_dates:
        return False
    wd = ny.weekday()           # Monday = 0
    if wd == 5:
        return False
    if wd == 4 and ny.time() >= _parse(settings.week_close_ny):
        return False
    if wd == 6 and ny.time() < _parse(settings.week_open_ny):
        return False
    return True


def active_sessions(now: datetime, settings) -> list[str]:
    """Names of the preferred sessions open right now."""
    names = []
    for name, zone, window in (("London", LONDON, settings.london_session),
                               ("New York", NEW_YORK, settings.newyork_session)):
        local = now.astimezone(zone)
        if local.weekday() < 5 and _within(local, window):
            names.append(name)
    return names
