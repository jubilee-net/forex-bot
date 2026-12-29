"""Official Meta WhatsApp Cloud API: outbound alerts and a locked-down command webhook.

Commands only READ the latest snapshot. None can change settings, clear pauses or trade.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import time
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import requests
from fastapi import FastAPI, Request, Response

from . import assistant

log = logging.getLogger(__name__)
COMMANDS = ("STATUS", "SIGNAL", "ANALYSE", "RISK", "REPORT", "HELP", "EXPLAIN <term>")


@dataclass(frozen=True)
class WhatsAppConfig:
    access_token: str
    phone_number_id: str
    recipient: str            # your number, digits only, e.g. 2547XXXXXXXX
    app_secret: str
    verify_token: str
    graph_version: str
    template: str = ""
    template_language: str = "en"

    @classmethod
    def from_env(cls) -> "WhatsAppConfig":
        g = lambda k, d="": os.getenv(k, d).strip()
        return cls(g("WHATSAPP_ACCESS_TOKEN"), g("WHATSAPP_PHONE_NUMBER_ID"),
                   g("WHATSAPP_RECIPIENT").lstrip("+"), g("WHATSAPP_APP_SECRET"),
                   g("WHATSAPP_VERIFY_TOKEN"), g("WHATSAPP_GRAPH_VERSION"),
                   g("WHATSAPP_TEMPLATE_NAME"), g("WHATSAPP_TEMPLATE_LANGUAGE", "en"))

    @property
    def can_send(self) -> bool:
        return bool(self.access_token and self.phone_number_id.isdigit()
                    and self.recipient.isdigit() and self.graph_version.startswith("v"))

    @property
    def can_receive(self) -> bool:
        return self.can_send and bool(self.app_secret) and len(self.verify_token) >= 16


def send(cfg: WhatsAppConfig, text: str, post=requests.post, use_template: bool = True) -> bool:
    """Send one message to the single allow-listed number. Never logs the token."""
    if not cfg.can_send:
        return False
    body: dict = {"messaging_product": "whatsapp", "to": cfg.recipient}
    if cfg.template and use_template:
        flat = " | ".join(x.strip() for x in text.splitlines() if x.strip())
        body.update(type="template", template={
            "name": cfg.template, "language": {"code": cfg.template_language},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": flat[:900]}]}]})
    else:
        body.update(type="text", text={"body": text[:4000]})
    try:
        r = post(f"https://graph.facebook.com/{cfg.graph_version}/{cfg.phone_number_id}/messages",
                 headers={"Authorization": f"Bearer {cfg.access_token}"}, json=body, timeout=10)
    except requests.RequestException as exc:
        log.warning("WhatsApp send failed: %s", type(exc).__name__)
        return False
    if r.status_code >= 300:
        log.warning("WhatsApp send rejected: HTTP %s", r.status_code)
        return False
    return True


def valid_signature(app_secret: str, raw: bytes, header: str | None) -> bool:
    if not app_secret or not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(header[7:].encode(), expected.encode())


def reply_to(command: str, snapshot_file: Path, max_age: int = 180) -> str:
    words = " ".join(command.split()).strip()
    upper = words.upper()
    if upper == "HELP":
        return "Commands: " + ", ".join(COMMANDS) + ". Read only; demo signals only."
    if upper.startswith("EXPLAIN "):
        return assistant.define(words[8:])
    if upper not in ("STATUS", "SIGNAL", "ANALYSE", "RISK", "REPORT"):
        return "Unknown command. Send HELP."
    try:
        snap = json.loads(Path(snapshot_file).read_text(encoding="utf-8"))
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(snap["time"])).total_seconds()
        if not 0 <= age <= max_age:
            raise ValueError("stale")
    except (OSError, ValueError, KeyError, TypeError):
        return "DATA UNAVAILABLE: start the ForexPilot monitor on your PC."
    if upper == "RISK":
        return assistant.risk_text(snap)
    if upper == "STATUS":
        return f"{snap['mode']}: {snap['status']}. " + ("; ".join(snap["blocks"]) or "All checks passed")
    if upper == "SIGNAL":
        p = snap.get("plan")
        if snap["status"] != "SIGNAL" or not p:
            return "NO TRADE right now. Send ANALYSE for reasons."
        return (f"DEMO SIGNAL {p['side']} @ {p['entry']} SL {p['stop_loss']} TP {p['take_profit']} "
                f"lot {p['lot']} risk ${p['risk_usd']}. {assistant.DISCLAIMER}")
    if upper == "REPORT":
        return assistant.risk_text(snap) + f"\nStatus now: {snap['status']}"
    return assistant.explain(snap)


def create_app(cfg: WhatsAppConfig, snapshot_file: Path, sender=send, clock=time.time):
    """FastAPI webhook. Expose it only through HTTPS (see the manual)."""
    if not cfg.can_receive:
        raise RuntimeError("WhatsApp webhook is not fully configured; see .env.example")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    seen: deque = deque(maxlen=500)
    recent: deque = deque(maxlen=10)

    @app.get("/webhook")
    def verify(request: Request):
        q = request.query_params
        if q.get("hub.mode") == "subscribe" and hmac.compare_digest(
                q.get("hub.verify_token", "").encode(), cfg.verify_token.encode()):
            return Response(q.get("hub.challenge", ""), media_type="text/plain")
        return Response(status_code=403)

    @app.post("/webhook")
    async def receive(request: Request):
        raw = bytearray()
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 100_000:
                return Response(status_code=413)
        if not valid_signature(cfg.app_secret, bytes(raw), request.headers.get("x-hub-signature-256")):
            return Response(status_code=403)
        try:
            payload = json.loads(bytes(raw))
            values = [c["value"] for e in payload["entry"] for c in e["changes"]]
            messages = [m for v in values
                        if v.get("metadata", {}).get("phone_number_id") == cfg.phone_number_id
                        for m in v.get("messages", [])]
        except (ValueError, KeyError, TypeError, AttributeError):
            return Response(status_code=400)
        for m in messages:
            try:
                if m["from"] != cfg.recipient or m["type"] != "text" or m["id"] in seen:
                    continue
                if abs(clock() - int(m["timestamp"])) > 300:
                    continue
                text = m["text"]["body"]
                if not isinstance(text, str) or len(text) > 100:
                    continue
            except (KeyError, TypeError, ValueError):
                continue
            seen.append(m["id"])
            now = clock()
            while recent and now - recent[0] > 60:
                recent.popleft()
            if len(recent) >= 5:
                continue                       # rate limit: 5 replies per minute
            recent.append(now)
            sender(cfg, reply_to(text, snapshot_file), use_template=False)
        return Response(status_code=200)

    return app
