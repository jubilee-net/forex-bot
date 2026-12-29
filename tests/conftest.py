import pandas as pd
import pytest

from forexpilot.config import Settings
from forexpilot.risk import SymbolSpec


@pytest.fixture
def settings(tmp_path):
    return Settings(data_dir=tmp_path).validate()


@pytest.fixture
def spec():
    return SymbolSpec("EURUSDm", 5, 0.00001, 0.00001, 1.0, 100000.0, 0.01, 200.0, 0.01, 0)


def frame(n=80, step=0.0002, freq="h", start="2027-01-04"):
    rows = []
    for i in range(n):
        o = 1.05 + i * step
        rows.append((o, o + abs(step) + 0.0003, o - 0.0003, o + step))
    df = pd.DataFrame(rows, columns=["open", "high", "low", "close"])
    df.insert(0, "time", pd.date_range(start, periods=n, freq=freq, tz="UTC"))
    return df
