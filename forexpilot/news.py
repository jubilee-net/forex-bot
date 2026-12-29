"""High-impact EUR/USD news blackout. Fails closed: no trustworthy calendar, no signal.

File format (UTF-8):
    # generated_utc=2027-01-04T08:00:00+00:00
    # covered_until_utc=2027-01-05T08:00:00+00:00
    time_utc,currency,impact,title
    2027-01-04T13:30:00+00:00,USD,high,Example title
"""
from __future__ import annotations

import csv
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path


@dataclass(frozen=True)
class NewsEvent:
    time: datetime
    currency: str
    impact: str
    title: str


@dataclass
class NewsStatus:
    ok: bool                       # True only if data is valid AND we are outside a blackout
    message: str
    data_valid: bool = False
    upcoming: list = field(default_factory=list)


def _utc(text: str) -> datetime:
    value = datetime.fromisoformat(text.strip().replace("Z", "+00:00"))
    if value.tzinfo is None:
        raise ValueError(f"time without UTC offset: {text}")
    return value.astimezone(timezone.utc)


def read_calendar(path: Path):
    """Return (metadata, events). Raises on anything malformed."""
    meta, rows = {}, []
    for line in Path(path).read_text(encoding="utf-8-sig", errors="strict").splitlines():
        if line.startswith("#"):
            key, _, value = line[1:].partition("=")
            meta[key.strip()] = value.strip()
        elif line.strip():
            rows.append(line)
    reader = csv.DictReader(rows)
    if reader.fieldnames != ["time_utc", "currency", "impact", "title"]:
        raise ValueError("calendar header must be time_utc,currency,impact,title")
    events = []
    for r in reader:
        if r["currency"] is None or r["impact"] is None or r["title"] is None:
            raise ValueError("calendar row is incomplete")
        impact = r["impact"].strip().lower()
        if impact not in ("high", "medium", "low"):
            raise ValueError(f"unknown impact {impact!r}")
        events.append(NewsEvent(_utc(r["time_utc"]), r["currency"].strip().upper(), impact, r["title"].strip()))
    return meta, events


def calendar_path(settings, common_dir: str | None) -> Path | None:
    if settings.news_file:
        return Path(settings.news_file)
    if settings.news_provider == "manual":
        return Path(settings.data_dir) / "calendar_manual.csv"
    if settings.news_provider == "mt5" and common_dir:
        return Path(common_dir) / "Files" / "forexpilot_calendar.csv"
    return None


def check_news(now: datetime, settings, common_dir: str | None = None) -> NewsStatus:
    """Evaluate the blackout. Any doubt returns ok=False."""
    fail = lambda why: NewsStatus(False, f"NEWS CHECK UNAVAILABLE - {why}. Check the calendar manually.")
    if settings.news_provider == "none":
        return fail("no calendar provider is configured")
    path = calendar_path(settings, common_dir)
    if path is None or not path.is_file():
        return fail("calendar file not found")
    try:
        meta, events = read_calendar(path)
        generated, covered = _utc(meta["generated_utc"]), _utc(meta["covered_until_utc"])
    except (OSError, ValueError, KeyError, csv.Error, UnicodeError) as exc:
        return fail(f"calendar file is invalid ({type(exc).__name__})")

    window = timedelta(minutes=settings.news_blackout_minutes)
    max_age = (timedelta(minutes=settings.news_max_age_minutes) if settings.news_provider == "mt5"
               else timedelta(hours=24))
    if not -timedelta(minutes=2) <= now - generated <= max_age:
        return fail("calendar data is out of date (is the MT5 calendar service running?)")
    if covered < now + window:
        return fail("calendar does not cover the next 30 minutes")

    relevant = [e for e in events if e.impact == "high" and e.currency in ("EUR", "USD")]
    upcoming = sorted((e for e in relevant if e.time >= now - window), key=lambda e: e.time)[:5]
    for e in upcoming:
        if abs(now - e.time) <= window:
            return NewsStatus(False, f"News blackout: {e.currency} {e.title}", True, upcoming)
    return NewsStatus(True, f"News filter active ({settings.news_provider}); no blackout now", True, upcoming)
