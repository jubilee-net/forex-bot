"""Settings. Loaded from .env and validated. Safety limits can be tightened, never loosened."""
from __future__ import annotations

import os
from dataclasses import dataclass, field, fields
from datetime import date
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent


class ConfigError(ValueError):
    """Raised when a setting is missing, malformed or unsafe."""


@dataclass(frozen=True)
class Settings:
    symbol: str = "EURUSDm"
    initial_reference_usd: float = 10_000.0
    risk_per_trade_pct: float = 0.25
    max_daily_loss_pct: float = 1.0
    max_open_positions: int = 1
    min_reward_risk: float = 2.0
    max_consecutive_losses: int = 2
    max_trades_per_day: int = 2
    max_drawdown_pct: float = 5.0
    max_spread_pips: float = 2.0
    atr_stop_multiplier: float = 1.5
    min_stop_pips: float = 5.0
    commission_per_lot_usd: float = 0.0
    slippage_pips: float = 0.2
    min_rule_score: int = 75
    max_entry_drift_atr: float = 0.5
    broker_utc_offset_hours: float = 0.0
    max_tick_age_seconds: int = 60
    london_session: str = "08:00-17:00"
    newyork_session: str = "08:00-17:00"
    week_open_ny: str = "18:00"      # Sunday, New York time
    week_close_ny: str = "16:00"     # Friday, New York time
    blocked_dates: tuple[date, ...] = field(default_factory=tuple)
    news_provider: str = "mt5"       # mt5 | manual | none
    news_file: str = ""
    news_blackout_minutes: int = 30
    news_max_age_minutes: int = 10
    swap_long_pips: float = -0.8     # backtest only, per night
    swap_short_pips: float = 0.0     # backtest only, per night
    data_dir: Path = ROOT / "data"

    def validate(self) -> "Settings":
        """Reject unsafe or nonsensical values (fail closed)."""
        caps = [
            ("risk_per_trade_pct", self.risk_per_trade_pct, 0.25),
            ("max_daily_loss_pct", self.max_daily_loss_pct, 1.0),
            ("max_open_positions", self.max_open_positions, 1),
            ("max_consecutive_losses", self.max_consecutive_losses, 2),
            ("max_trades_per_day", self.max_trades_per_day, 2),
            ("max_drawdown_pct", self.max_drawdown_pct, 5.0),
            ("max_spread_pips", self.max_spread_pips, 2.0),
        ]
        for name, value, cap in caps:
            if not 0 < value <= cap:
                raise ConfigError(f"{name}={value} is not allowed; it must be above 0 and at most {cap}")
        if not self.min_reward_risk >= 2.0:
            raise ConfigError("min_reward_risk must be at least 2.0")
        if self.symbol != "EURUSDm":
            raise ConfigError("This release supports EURUSDm only")
        if not self.initial_reference_usd > 0:
            raise ConfigError("initial_reference_usd must be positive")
        if not 0.5 <= self.atr_stop_multiplier <= 10:
            raise ConfigError("atr_stop_multiplier must be between 0.5 and 10")
        if not 75 <= self.min_rule_score <= 100:
            raise ConfigError("min_rule_score must be between 75 and 100")
        for name in ("min_stop_pips", "commission_per_lot_usd", "slippage_pips", "max_entry_drift_atr"):
            if not getattr(self, name) >= 0:
                raise ConfigError(f"{name} cannot be negative")
        if not -12 <= self.broker_utc_offset_hours <= 14:
            raise ConfigError("broker_utc_offset_hours is out of range")
        if not 5 <= self.max_tick_age_seconds <= 300:
            raise ConfigError("max_tick_age_seconds must be between 5 and 300")
        if self.news_blackout_minutes < 30:
            raise ConfigError("news_blackout_minutes must be at least 30")
        if not 1 <= self.news_max_age_minutes <= 60:
            raise ConfigError("news_max_age_minutes must be between 1 and 60")
        if self.news_provider not in ("mt5", "manual", "none"):
            raise ConfigError("news_provider must be mt5, manual or none")
        return self


def load_settings(env_file: Path | None = None) -> Settings:
    """Build Settings from environment variables prefixed FP_ (for example FP_MAX_SPREAD_PIPS)."""
    load_dotenv(env_file or ROOT / ".env", override=False)
    values: dict = {}
    for f in fields(Settings):
        raw = os.getenv("FP_" + f.name.upper(), "").strip()
        if not raw:
            continue
        try:
            if f.name == "blocked_dates":
                values[f.name] = tuple(date.fromisoformat(x.strip()) for x in raw.split(",") if x.strip())
            elif f.name == "data_dir":
                values[f.name] = Path(raw)
            elif isinstance(f.default, int):
                values[f.name] = int(raw)
            elif isinstance(f.default, float):
                values[f.name] = float(raw)
            else:
                values[f.name] = raw
        except ValueError as exc:
            raise ConfigError(f"FP_{f.name.upper()} has an invalid value: {raw!r}") from exc
    return Settings(**values).validate()
