import matplotlib

matplotlib.use("Agg")

import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from zeeland.analysis import figures as fg  # noqa: E402
from zeeland.model.tide import components  # noqa: E402


def _fake_run(days=20):
    """A Run without the master: two gauges, model = observed tide scaled and shifted."""
    t = pd.date_range("2019-03-01", periods=days * 144, freq="10min")
    obs, mod = {}, {}
    for s, amp in (("a", 1.5), ("b", 1.0)):
        c = components(np.array([amp, 0.4]), np.array([20.0, 60.0]), ["M2", "S2"])
        obs[s] = hatyan_pred(c, t)
        mod[s] = 0.9 * obs[s] + 0.05
    run = fg.Run.__new__(fg.Run)
    run.run_id, run.attrs = "run_20190301_001", {"label": "test"}
    run.obs, run.model = pd.DataFrame(obs), pd.DataFrame(mod)
    run.start = t[0]
    run.station_name = {"a": "Gauge A", "b": "Gauge B"}
    run.xy = {"a": (0.0, 0.0), "b": (1000.0, 0.0)}
    return run


def hatyan_pred(comp, t):
    import hatyan

    return pd.Series(hatyan.prediction(comp, times=t.tz_localize("UTC"))["values"].to_numpy(), t)


def test_skill_table_and_constituent_figure(tmp_path):
    fg.style()
    run = _fake_run()
    table = fg.skill(run)
    assert abs(table.loc["a", "M2_amp_err_m"] - (-0.15)) < 0.01  # 0.9 x 1.5 m
    assert abs(table.loc["a", "bias_m"] - 0.05) < 0.01
    fg.write_skill_table(table, run, tmp_path)
    assert "Gauge A" in (tmp_path / "skill.md").read_text()
    assert pd.read_csv(tmp_path / "skill.csv", index_col=0).shape[0] == 2
    fg.constituents(table, run, tmp_path)
    fg.timeseries(run, "a", fg.peak_window(run), "peak", tmp_path)
    assert (tmp_path / "constituents.png").stat().st_size > 0
    assert (tmp_path / "timeseries_a_peak.svg").exists()


def test_short_run_has_no_constituents():
    run = _fake_run(days=5)
    assert not run.long_enough_for_constituents
    assert "M2_amp_err_m" not in fg.skill(run)


def test_comparison_flags_targets(tmp_path):
    run = _fake_run()  # model = 0.9 x observed + 5 cm: M2 error -15 cm (gauge a), -10 cm (b)
    df = fg.comparison([run, run], ["cal", "val"], [fg.skill(run)] * 2)
    a = df[(df["run"] == "cal") & (df["station_id"] == "a")].iloc[0]
    assert not a["M2_amp_ok"] and a["M2_phase_ok"] and a["rmse_ok"] is None  # not an RMSE gauge
    fg.write_comparison(df, tmp_path)
    fg.m2_error_plot(df, tmp_path)
    md = (tmp_path / "comparison.md").read_text()
    assert "cal vs val" in md and "-15 ✗" in md
    assert (tmp_path / "m2_errors.svg").exists()
    assert fg._signed(-0.4) == "0" and fg._signed(-3.6) == "-4" and fg._signed(2) == "+2"


def test_field_moments_high_low_flood_ebb():
    import numpy as np
    import pandas as pd

    from zeeland.analysis.figures import field_moments

    t = pd.date_range("2021-07-13", periods=75, freq="10min")
    # M2-like sine: high water at a quarter period, steepest rise at the start
    level = pd.Series(np.sin(2 * np.pi * np.arange(75) / 74.5), index=t)
    m = field_moments(level)
    assert m["high_water"] == t[19] and m["low_water"] == t[56]
    # rate = change since the previous sample: steepest fall between samples 37 and 38
    assert m["peak_flood"] == t[1] and m["peak_ebb"] == t[38]


def test_field_scales_keep_tides_and_fit_storms():
    from zeeland.analysis.figures import field_norm, speed_norm

    assert (field_norm(2.1).vmin, field_norm(2.1).vmax) == (-2.5, 2.5)  # tide: fixed
    assert field_norm(4.42).vmax == 4.5  # storm peak, half metres up
    assert speed_norm(0.9).vmax == 1.5 and speed_norm(1.7).vmax == 2.0
