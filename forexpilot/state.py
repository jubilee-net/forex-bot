"""Minimal persistent risk state, signed with HMAC so edits or corruption are detected.

Honest limit: the key lives on the same PC, so this detects corruption and casual editing,
not a determined person who deletes both files.
"""
from __future__ import annotations

import contextlib
import hashlib
import hmac
import json
import os
import secrets
import time
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path


class StateError(RuntimeError):
    """State cannot be trusted. Manual review is required."""


@dataclass
class RiskState:
    day: str = ""                       # Africa/Nairobi date
    day_start_equity: float = 0.0
    day_loss_usd: float = 0.0           # worst loss seen today
    daily_paused: bool = False
    manual_trades_today: int = 0
    detected_trades_today: int = 0
    consecutive_losses: int = 0
    loss_paused: bool = False
    high_water_equity: float = 0.0
    drawdown_paused: bool = False
    seen_closed: list = field(default_factory=list)   # recently counted position ids
    tracking_since: float = 0.0         # unix time; closed trades before this are ignored
    signal: dict = field(default_factory=dict)        # last signal issued (one per H1 candle)

    @property
    def trades_today(self) -> int:
        return max(self.manual_trades_today, self.detected_trades_today)


class StateStore:
    def __init__(self, data_dir: Path):
        self.dir = Path(data_dir)
        self.path = self.dir / "risk_state.json"
        self.key_path = self.dir / "risk_state.key"
        self.lock_path = self.dir / "risk_state.lock"

    @contextlib.contextmanager
    def locked(self, timeout: float = 5.0):
        """Stop the dashboard and monitor writing at the same moment."""
        self.dir.mkdir(parents=True, exist_ok=True)
        end = time.time() + timeout
        while True:
            try:
                fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                break
            except (FileExistsError, PermissionError):
                with contextlib.suppress(OSError):
                    if time.time() - self.lock_path.stat().st_mtime > 30:
                        self.lock_path.unlink()
                        continue
                if time.time() > end:
                    raise StateError("Risk state is locked by another process")
                time.sleep(0.05)
        try:
            yield
        finally:
            os.close(fd)
            with contextlib.suppress(OSError):
                self.lock_path.unlink()

    def _sign(self, payload: dict, key: bytes) -> str:
        blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
        return hmac.new(key, blob, hashlib.sha256).hexdigest()

    def load(self) -> RiskState:
        """Return the state; a brand-new install gets an empty one. Never silently resets."""
        has_state, has_key = self.path.exists(), self.key_path.exists()
        if not has_state and not has_key:
            return RiskState()
        if not (has_state and has_key):
            raise StateError("Risk state or its key is missing. Manual review required (see manual).")
        try:
            doc = json.loads(self.path.read_text(encoding="utf-8"))
            key = bytes.fromhex(self.key_path.read_text(encoding="utf-8").strip())
            payload = doc["state"]
            if not hmac.compare_digest(doc["signature"], self._sign(payload, key)):
                raise StateError("Risk state signature does not match. Manual review required.")
            if set(payload) != {f.name for f in fields(RiskState)}:
                raise StateError("Risk state has unexpected fields. Manual review required.")
            return RiskState(**payload)
        except StateError:
            raise
        except Exception as exc:
            raise StateError(f"Risk state is unreadable ({type(exc).__name__}). Manual review required.") from exc

    def save(self, state: RiskState) -> None:
        self.dir.mkdir(parents=True, exist_ok=True)
        if not self.key_path.exists():
            self.key_path.write_text(secrets.token_hex(32), encoding="utf-8")
        key = bytes.fromhex(self.key_path.read_text(encoding="utf-8").strip())
        payload = asdict(state)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"state": payload, "signature": self._sign(payload, key)}, indent=2),
                       encoding="utf-8")
        for attempt in range(10):
            try:
                os.replace(tmp, self.path)
                return
            except PermissionError:      # Windows: antivirus or another reader holds the file
                time.sleep(0.05 * (attempt + 1))
        raise StateError("Could not save the risk state")

    def archive(self) -> None:
        """Move state and key aside (used only by the explicit manual reset)."""
        stamp = time.strftime("%Y%m%d-%H%M%S")
        for p in (self.path, self.key_path):
            if p.exists():
                p.rename(p.with_name(f"{p.name}.{stamp}.bak"))
