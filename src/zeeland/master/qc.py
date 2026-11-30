"""Quality flags for water level series. Values are never changed or removed, only flagged."""

import numpy as np
import pandas as pd

FLAGS = {"good": 0, "suspect": 1, "bad": 2, "missing": 3, "interpolated": 4}


def flag_attrs(variable: str) -> dict:
    return {
        "long_name": f"quality flag for {variable}",
        "standard_name": "status_flag",
        "flag_values": np.array(list(FLAGS.values()), dtype="int8"),
        "flag_meanings": " ".join(FLAGS),
    }


def flag_series(
    level: pd.Series,
    *,
    interpolated: pd.Series | None = None,
    suspect: pd.Series | None = None,
    spike_m: float,
    spike_window: int,
    flat_steps: int,
    valid_range: tuple[float, float],
) -> np.ndarray:
    """One flag per value; later rules win: interpolated < suspect < bad < missing.

    level: water level on a complete, regular time grid (gaps are NaN).
    interpolated / suspect: source-provided markers (e.g. RWS estimated values, odd codes).
    """
    flags = np.full(len(level), FLAGS["good"], dtype="int8")
    if interpolated is not None:
        flags[interpolated.to_numpy(dtype=bool)] = FLAGS["interpolated"]

    median = level.rolling(spike_window, center=True, min_periods=spike_window // 2 + 1).median()
    spike = (level - median).abs() > spike_m
    run_length = level.groupby((level != level.shift()).cumsum()).transform("size")
    flat = (run_length >= flat_steps) & level.notna()
    odd = suspect.to_numpy(dtype=bool) if suspect is not None else False
    flags[(spike | flat).to_numpy() | odd] = FLAGS["suspect"]

    lo, hi = valid_range
    flags[((level < lo) | (level > hi)).to_numpy()] = FLAGS["bad"]
    flags[level.isna().to_numpy()] = FLAGS["missing"]
    return flags
