"""Model vs gauge water level statistics (observations are only read, never changed)."""

import numpy as np
import pandas as pd


def compare(model: pd.Series, obs: pd.Series, max_lag: str = "3h") -> dict:
    """Statistics over the times both series have data, after putting the model on obs times.

    amplitude_ratio = std(model) / std(obs) (tidal amplitude proxy over the window);
    lag_min > 0 means the model is late.
    """
    model = model.reindex(obs.index, method="nearest", tolerance=pd.Timedelta("5min"))
    both = pd.concat({"m": model, "o": obs}, axis=1).dropna()
    m, o = both["m"], both["o"]
    step = both.index.to_series().diff().median()
    lags = range(-int(pd.Timedelta(max_lag) / step), int(pd.Timedelta(max_lag) / step) + 1)
    corr = [o.corr(m.shift(-k)) for k in lags]
    return {
        "n": int(both.shape[0]),
        "bias_m": float((m - o).mean()),
        "rmse_m": float(np.sqrt(((m - o) ** 2).mean())),
        "corr": float(o.corr(m)),
        "amplitude_ratio": float(m.std() / o.std()),
        "range_obs_m": float(o.max() - o.min()),
        "range_model_m": float(m.max() - m.min()),
        "lag_min": float(list(lags)[int(np.nanargmax(corr))] * step / pd.Timedelta("1min")),
    }
