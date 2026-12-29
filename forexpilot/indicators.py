"""Technical indicators. All are causal: a value at row i uses rows 0..i only."""
from __future__ import annotations

import numpy as np
import pandas as pd


def _seeded_smooth(series: pd.Series, period: int, alpha: float) -> pd.Series:
    """Recursive average seeded with the simple mean of the first `period` valid values."""
    values = series.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    valid = np.flatnonzero(~np.isnan(values))
    if len(valid) >= period:
        start = valid[0] + period - 1
        out[start] = values[valid[0] : start + 1].mean()
        for i in range(start + 1, len(values)):
            out[i] = out[i - 1] + alpha * (values[i] - out[i - 1])
    return pd.Series(out, index=series.index)


def ema(series: pd.Series, period: int) -> pd.Series:
    """Exponential moving average, SMA seeded."""
    return _seeded_smooth(series, period, 2 / (period + 1))


def wilder(series: pd.Series, period: int) -> pd.Series:
    """Wilder smoothing, used by RSI and ATR."""
    return _seeded_smooth(series, period, 1 / period)


def rsi(close: pd.Series, period: int = 14) -> pd.Series:
    """Relative Strength Index (Wilder)."""
    change = close.diff()
    gain = wilder(change.clip(lower=0), period)
    loss = wilder(-change.clip(upper=0), period)
    total = gain + loss
    result = 100 * gain / total
    return result.where(total != 0, 50.0).where(gain.notna())


def macd(close: pd.Series, fast: int = 12, slow: int = 26, signal: int = 9):
    """Return (macd line, signal line, histogram)."""
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return line, sig, line - sig


def stochastic(high, low, close, k: int = 14, smooth: int = 3, d: int = 3):
    """Slow stochastic (14,3,3) with simple-average smoothing. Returns (%K, %D)."""
    lowest = low.rolling(k).min()
    span = high.rolling(k).max() - lowest
    raw = (100 * (close - lowest) / span).where(span != 0, 50.0).where(span.notna())
    slow_k = raw.rolling(smooth).mean()
    return slow_k, slow_k.rolling(d).mean()


def atr(high, low, close, period: int = 14) -> pd.Series:
    """Average True Range (Wilder)."""
    prev = close.shift(1)
    tr = pd.concat([high - low, (high - prev).abs(), (low - prev).abs()], axis=1).max(axis=1)
    tr.iloc[:1] = np.nan  # first bar has no previous close
    return wilder(tr, period)


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """Return a copy of an OHLC frame with every indicator column added."""
    out = df.copy()
    out["ema20"] = ema(out["close"], 20)
    out["ema50"] = ema(out["close"], 50)
    out["rsi"] = rsi(out["close"])
    out["macd"], out["macd_signal"], out["macd_hist"] = macd(out["close"])
    out["stoch_k"], out["stoch_d"] = stochastic(out["high"], out["low"], out["close"])
    out["atr"] = atr(out["high"], out["low"], out["close"])
    return out
