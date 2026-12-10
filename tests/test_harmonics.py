import hatyan
import numpy as np
import pandas as pd

from zeeland.analysis.harmonics import constituent_errors, m2_cost
from zeeland.model.tide import components


def _series(amp, phase, start="2019-03-01", days=30):
    t = pd.date_range(start, periods=days * 144, freq="10min")
    comp = components(np.array([amp, 0.4, 0.1]), np.array([phase, 60.0, 30.0]), ["M2", "S2", "M4"])
    values = hatyan.prediction(comp, times=t.tz_localize("UTC"))["values"]
    return pd.Series(values.to_numpy(), t)


def test_constituent_errors_recover_amplitude_and_phase():
    obs = _series(1.5, 20.0)
    model = _series(1.4, 30.0)
    e = constituent_errors(model, obs)
    assert abs(e["M2"]["amp_err_m"] - (-0.1)) < 0.005
    assert abs(e["M2"]["phase_err_deg"] - 10.0) < 0.5
    assert abs(e["S2"]["amp_err_m"]) < 0.005 and e["analysis"]["const_list"] == "month"


def test_phase_error_wraps_and_cost_is_zero_for_identical_series():
    obs = _series(1.0, 355.0)
    e = constituent_errors(_series(1.0, 5.0), obs)
    assert abs(e["M2"]["phase_err_deg"] - 10.0) < 0.5
    assert m2_cost({"a": constituent_errors(obs, obs)}) < 1e-6


def test_const_list_follows_window_length():
    import pytest

    from zeeland.analysis.harmonics import const_list_for

    assert [const_list_for(d) for d in (400, 61, 20)] == ["year", "month", "springneap"]
    with pytest.raises(ValueError, match="too short"):
        const_list_for(7)
