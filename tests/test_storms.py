import numpy as np
import pandas as pd

from zeeland.analysis.storms import peak


def test_peak_matches_model_peak_near_the_observed_one():
    t = pd.date_range("2023-12-21", periods=6 * 48, freq="10min")
    obs = pd.Series(np.exp(-(((t - t[150]) / pd.Timedelta("2h")) ** 2)) * 3.5, index=t)
    # model: 0.3 m lower, 40 min late, plus a higher peak more than 12 h away (ignored)
    model = pd.Series(np.exp(-(((t - t[154]) / pd.Timedelta("2h")) ** 2)) * 3.2, index=t)
    model.iloc[5] = 4.0
    p = peak(obs, model)
    assert np.isclose(p["peak_err_m"], -0.3, atol=1e-6)
    assert p["peak_time_err_min"] == 40.0
    assert p["peak_time_obs"] == f"{t[150]:%Y-%m-%d %H:%M}"
