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
