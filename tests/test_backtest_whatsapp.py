import hashlib
import hmac
import json
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import pytest
from fastapi.testclient import TestClient

from forexpilot import backtest, whatsapp
from forexpilot.strategy import Decision

from .conftest import frame


def run(settings, spec, monkeypatch, h1, **kw):
    monkeypatch.setattr(backtest, "evaluate", lambda *a: Decision(side="BUY", score=85))
    return backtest.run_backtest(h1, backtest.resample_h4(h1), spec, settings, [], **kw)


def spiky(n):
    """Quiet candles, with every 7th candle wide enough to touch both stop and target."""
    h1 = frame(n, step=0.0)
    h1.loc[::7, "high"] += 0.02
    h1.loc[::7, "low"] -= 0.02
    return h1


def test_stop_wins_when_both_levels_touched(settings, spec, monkeypatch):
    h1 = spiky(120)
    result = run(settings, spec, monkeypatch, h1)
    assert result.trades and all(t.outcome == "stop" and t.pnl < 0 for t in result.trades)


def test_backtest_respects_daily_limits(settings, spec, monkeypatch):
    h1 = spiky(400)
    result = run(settings, spec, monkeypatch, h1)
    per_day = {}
    for t in result.trades:
        day = datetime.fromisoformat(t.entry_time).astimezone(backtest.NAIROBI).date()
        per_day[day] = per_day.get(day, 0) + 1
    assert per_day and max(per_day.values()) <= 2
    assert all(abs(t.pnl) <= 30 for t in result.trades)


def test_backtest_report_and_news_warning(settings, spec):
    h1 = frame(600)
    result = backtest.run_backtest(h1, backtest.resample_h4(h1), spec, settings, None)
    out = backtest.report(result)
    assert any("NEWS FILTER NOT APPLIED" in w for w in out["warnings"])
    assert {"trades", "win_rate_pct", "expectancy_usd", "profit_factor", "max_drawdown_pct",
            "average_win_usd", "average_loss_usd"} <= set(out["overall"])


CFG = whatsapp.WhatsAppConfig("token", "123", "254700000000", "secret", "v" * 20, "v99.0")


@pytest.fixture
def web(tmp_path):
    snap = tmp_path / "snapshot.json"
    snap.write_text(json.dumps({"time": datetime.now(timezone.utc).isoformat(),
                                "mode": "DEMO / SIGNALS ONLY", "status": "NO TRADE", "blocks": []}))
    sent = []
    app = whatsapp.create_app(CFG, snap, sender=lambda c, text, **k: sent.append(text), clock=lambda: 1000)
    return TestClient(app), sent


def post(client, sender="254700000000", mid="a", text="STATUS", secret="secret", ts=1000, phone="123"):
    body = json.dumps({"entry": [{"changes": [{"value": {
        "metadata": {"phone_number_id": phone},
        "messages": [{"from": sender, "id": mid, "type": "text", "timestamp": str(ts),
                      "text": {"body": text}}]}}]}]}).encode()
    sig = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return client.post("/webhook", content=body, headers={"X-Hub-Signature-256": "sha256=" + sig})


def test_webhook_verify(web):
    client, _ = web
    ok = client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "v" * 20,
                                        "hub.challenge": "42"})
    assert ok.text == "42"
    assert client.get("/webhook", params={"hub.mode": "subscribe", "hub.verify_token": "x"}).status_code == 403


def test_webhook_security(web):
    client, sent = web
    assert post(client, secret="wrong").status_code == 403
    post(client, sender="254711111111", mid="b")
    post(client, ts=10, mid="c")
    post(client, phone="999", mid="d")
    assert sent == []
    post(client, mid="e")
    post(client, mid="e")                 # replay
    assert len(sent) == 1 and "DEMO" in sent[0]


def test_webhook_rate_limit_and_unknown_command(web):
    client, sent = web
    for i in range(8):
        post(client, mid=str(i), text="BUY NOW")
    assert len(sent) == 5 and "Unknown command" in sent[0]


def test_send_uses_template_and_hides_failures():
    calls = []
    fake = lambda url, **kw: calls.append(kw["json"]) or NS(status_code=200)
    cfg = whatsapp.WhatsAppConfig("t", "1", "2", "s", "v", "v99.0", template="alert")
    assert whatsapp.send(cfg, "a\nb", post=fake)
    assert calls[0]["template"]["components"][0]["parameters"][0]["text"] == "a | b"
    assert not whatsapp.send(cfg, "x", post=lambda *a, **k: NS(status_code=401))
