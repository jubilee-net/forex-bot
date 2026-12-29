from dataclasses import replace
from datetime import date, datetime, timedelta, timezone

from forexpilot import news, sessions

U = lambda *a: datetime(*a, tzinfo=timezone.utc)


def test_london_daylight_saving(settings):
    assert "London" not in sessions.active_sessions(U(2027, 1, 11, 7, 30), settings)   # GMT
    assert "London" in sessions.active_sessions(U(2027, 7, 12, 7, 30), settings)       # BST


def test_new_york_daylight_saving(settings):
    assert "New York" not in sessions.active_sessions(U(2027, 1, 11, 12, 30), settings)
    assert "New York" in sessions.active_sessions(U(2027, 7, 12, 12, 30), settings)


def test_weekend_and_blocked_dates(settings):
    assert not sessions.market_open(U(2027, 1, 9, 12), settings)     # Saturday
    assert not sessions.market_open(U(2027, 1, 8, 21, 30), settings) # Friday after NY close buffer
    assert not sessions.market_open(U(2027, 1, 10, 22), settings)    # Sunday before 18:00 NY
    assert sessions.market_open(U(2027, 1, 11, 14), settings)
    assert not sessions.market_open(U(2027, 1, 11, 14), replace(settings, blocked_dates=(date(2027, 1, 11),)))


def write(path, now, events, age=0, cover=24):
    lines = [f"# generated_utc={(now - timedelta(minutes=age)).isoformat()}",
             f"# covered_until_utc={(now + timedelta(hours=cover)).isoformat()}",
             "time_utc,currency,impact,title"]
    lines += [f"{t.isoformat()},{c},high,Test event" for t, c in events]
    path.write_text("\n".join(lines))


def check(settings, tmp_path, events=(), **kw):
    now = U(2027, 1, 11, 14, 0)
    path = tmp_path / "cal.csv"
    write(path, now, [(now + timedelta(minutes=m), c) for m, c in events], **kw)
    return news.check_news(now, replace(settings, news_file=str(path)))


def test_blackout_both_sides(settings, tmp_path):
    for minutes in (30, -30, 0):
        assert not check(settings, tmp_path, [(minutes, "USD")]).ok
    for minutes in (31, -31):
        assert check(settings, tmp_path, [(minutes, "EUR")]).ok
    assert check(settings, tmp_path, [(0, "GBP")]).ok


def test_news_fails_closed(settings, tmp_path):
    now = U(2027, 1, 11, 14, 0)
    assert not news.check_news(now, replace(settings, news_provider="none")).ok
    assert not news.check_news(now, settings, str(tmp_path)).ok       # file missing
    assert not check(settings, tmp_path, age=11).ok                   # stale
    assert not check(settings, tmp_path, cover=0).ok                  # no coverage
    bad = tmp_path / "bad.csv"
    bad.write_text("nonsense")
    assert not news.check_news(now, replace(settings, news_file=str(bad))).ok
