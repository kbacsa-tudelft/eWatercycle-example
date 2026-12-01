"""Tidal constituents of model and observed water levels with hatyan, same settings for both.

Both series are analysed on the times where both have data, with the hatyan constituent list
for the window length ("year" for a year or longer, else "month") and nodal factors on.
"""

import hatyan
import numpy as np
import pandas as pd

from zeeland.model.tide import SETTINGS

TARGETS = ("M2", "S2", "M4")  # spec section 8: M2 first, S2 and M4 secondary


def analyse(series: pd.Series, const_list: str) -> pd.DataFrame:
    """Amplitude A (m) and Greenwich phase lag phi_deg (UTC) per constituent."""
    ts = pd.DataFrame({"values": series.to_numpy()}, index=series.index.tz_localize("UTC"))
    return hatyan.analysis(ts, const_list, **SETTINGS)


def constituent_errors(model: pd.Series, obs: pd.Series, names=TARGETS) -> dict:
    """Per constituent: observed and model amplitude/phase, amplitude error (model - obs, m) and
    phase error (model - obs, degrees in [-180, 180); positive = model late)."""
    model = model.reindex(obs.index, method="nearest", tolerance=pd.Timedelta("5min"))
    both = pd.concat({"m": model, "o": obs}, axis=1).dropna()
    days = (both.index[-1] - both.index[0]) / pd.Timedelta("1D")
    const_list = "year" if days >= 365 else "month"
    cm, co = analyse(both["m"], const_list), analyse(both["o"], const_list)
    out = {}
    for n in names:
        dphi = (cm.loc[n, "phi_deg"] - co.loc[n, "phi_deg"] + 180.0) % 360.0 - 180.0
        out[n] = {
            "amp_obs_m": float(co.loc[n, "A"]),
            "amp_model_m": float(cm.loc[n, "A"]),
            "phase_obs_deg": float(co.loc[n, "phi_deg"]),
            "phase_model_deg": float(cm.loc[n, "phi_deg"]),
            "amp_err_m": float(cm.loc[n, "A"] - co.loc[n, "A"]),
            "phase_err_deg": float(dphi),
        }
    out["analysis"] = {"const_list": const_list, "n": int(both.shape[0]), "days": round(days, 2)}
    return out


def m2_cost(errors: dict[str, dict]) -> float:
    """Calibration objective over stations: RMS of the M2 vector error (m).

    The vector error |A_m e^(i phi_m) - A_o e^(i phi_o)| combines amplitude and phase error.
    """
    v = [
        abs(
            e["M2"]["amp_model_m"] * np.exp(1j * np.deg2rad(e["M2"]["phase_model_deg"]))
            - e["M2"]["amp_obs_m"] * np.exp(1j * np.deg2rad(e["M2"]["phase_obs_deg"]))
        )
        for e in errors.values()
    ]
    return float(np.sqrt(np.mean(np.square(v))))
