import numpy as np
import pandas as pd

from zeeland.analysis.validation import compare


def test_compare_detects_amplitude_and_lag():
    t = pd.date_range("2019-03-01", periods=6 * 24 * 3, freq="10min")
    w = 2 * np.pi / (12.42 * 3600)
    s = (t - t[0]).total_seconds().to_numpy()
    obs = pd.Series(2.0 * np.sin(w * s), t)
    model = pd.Series(1.5 * np.sin(w * (s - 1800)) + 0.1, t)  # 30 min late, 75 %, +0.1 m
    r = compare(model, obs)
    assert abs(r["amplitude_ratio"] - 0.75) < 0.01
    assert r["lag_min"] == 30.0
    assert abs(r["bias_m"] - 0.1) < 0.01


def test_compare_ignores_missing_obs():
    t = pd.date_range("2019-03-01", periods=100, freq="10min")
    obs = pd.Series(np.sin(np.arange(100) / 5.0), t)
    obs.iloc[10:20] = np.nan
    assert compare(obs.copy(), obs)["n"] == 90
