import numpy as np
import pandas as pd

from zeeland.ingest import gauge_report


def test_stats_coverage_gaps_and_range(monkeypatch) -> None:
    monkeypatch.setattr(gauge_report, "PERIOD_START", "2019-01-01")
    monkeypatch.setattr(gauge_report, "PERIOD_END", "2019-01-11")
    t = pd.date_range("2019-01-01", "2019-01-11", freq="10min", tz="UTC", inclusive="left")
    hours = (t - t[0]) / pd.Timedelta("1h")
    s = pd.Series(2.0 * np.sin(2 * np.pi * hours / 12.42), index=t)
    s["2019-01-04":"2019-01-05"] = np.nan  # two-day gap
    st = gauge_report.stats(s)
    assert abs(st["coverage"] - 0.8) < 0.01
    assert len(st["gaps"]) == 1
    assert 3.5 < st["mean_daily_range"] <= 4.0
