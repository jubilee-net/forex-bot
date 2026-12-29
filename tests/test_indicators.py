"""Reference values were produced with the independent TA-Lib library (MACD by hand formula)."""
import numpy as np
import pandas as pd
import pytest

from forexpilot.indicators import add_indicators, atr, ema, macd, rsi, stochastic
from forexpilot.patterns import detect_patterns

CLOSE = pd.Series([44.34, 44.09, 44.15, 43.61, 44.33, 44.83, 45.10, 45.42, 45.84, 46.08, 45.89, 46.03,
                   45.61, 46.28, 46.28, 46.00, 46.03, 46.41, 46.22, 45.64, 46.21, 46.25, 45.71, 46.45,
                   45.78, 45.35, 44.03, 44.18, 44.22, 44.57, 43.42, 42.66, 43.13, 44.00, 44.50, 44.80,
                   45.30, 45.10, 45.60, 46.00])
HIGH = CLOSE + 0.3 + (np.arange(40) % 3) * 0.1
LOW = CLOSE - 0.3 - (np.arange(40) % 4) * 0.05


def test_rsi_reference():
    values = rsi(CLOSE)
    assert values.iloc[[14, 19, 39]].tolist() == pytest.approx([70.464135, 57.915020, 59.507972], abs=1e-5)
    assert values.iloc[:14].isna().all()


def test_ema_reference():
    assert ema(CLOSE, 20).iloc[[19, 39]].tolist() == pytest.approx([45.409, 44.901086], abs=1e-5)


def test_atr_reference():
    assert atr(HIGH, LOW, CLOSE).iloc[[14, 39]].tolist() == pytest.approx([0.88, 0.941325], abs=1e-5)


def test_stochastic_reference():
    k, d = stochastic(HIGH, LOW, CLOSE)
    assert (k.iloc[39], d.iloc[39]) == pytest.approx((84.829523, 75.112244), abs=1e-5)


def test_macd_is_difference_of_emas():
    line, signal, hist = macd(CLOSE)
    assert line.iloc[39] == pytest.approx(ema(CLOSE, 12).iloc[39] - ema(CLOSE, 26).iloc[39])
    assert signal.iloc[39] == pytest.approx(ema(line, 9).iloc[39])
    assert hist.iloc[39] == pytest.approx(line.iloc[39] - signal.iloc[39])


def test_no_look_ahead():
    df = pd.DataFrame({"open": CLOSE, "high": HIGH, "low": LOW, "close": CLOSE})
    full, partial = add_indicators(df), add_indicators(df.iloc[:35])
    pd.testing.assert_frame_equal(full.iloc[:35], partial)


@pytest.mark.parametrize("prev,cur,name", [
    ((10, 10.1, 8.9, 9), (8.9, 10.6, 8.8, 10.5), "bullish_engulfing"),
    ((9, 10.1, 8.9, 10), (10.1, 10.2, 8.4, 8.5), "bearish_engulfing"),
    ((10, 10.1, 9, 9.2), (9, 9.22, 8.2, 9.2), "hammer"),
    ((9, 10, 8.9, 9.8), (9.9, 10.9, 9.69, 9.7), "shooting_star"),
    ((9, 10, 8.9, 9.8), (9.5, 10, 9, 9.51), "doji"),
])
def test_patterns(prev, cur, name):
    keys = ("open", "high", "low", "close")
    assert name in detect_patterns(dict(zip(keys, prev)), dict(zip(keys, cur)))
