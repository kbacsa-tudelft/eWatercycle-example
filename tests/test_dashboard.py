import pandas as pd

from zeeland.analysis import dashboard as dash


def _skill_csv(fig_root, run_id, rows):
    (fig_root / run_id).mkdir(parents=True)
    pd.DataFrame(rows).set_index("station_id").to_csv(fig_root / run_id / "skill.csv")


def test_run_skill_flags_and_headline(tmp_path, monkeypatch):
    monkeypatch.setattr(dash, "FIG", tmp_path)
    _skill_csv(
        tmp_path,
        "run_x",
        [
            # meets both M2 targets, RMSE gauge over target
            {"station_id": "vlissingen", "rmse_m": 0.20, "M2_amp_err_m": -0.05,
             "M2_phase_err_deg": 3.0},
            # amplitude 12 cm low: M2 fails; RMSE gauge under target
            {"station_id": "hansweert", "rmse_m": 0.10, "M2_amp_err_m": -0.12,
             "M2_phase_err_deg": -2.0},
            # phase 11 deg late: M2 fails; not an RMSE gauge
            {"station_id": "bath", "rmse_m": 0.50, "M2_amp_err_m": 0.02,
             "M2_phase_err_deg": 11.0},
        ],
    )  # fmt: skip
    s = dash.run_skill("run_x")
    assert s["vlissingen"]["M2_amp_ok"] and s["vlissingen"]["M2_phase_ok"]
    assert not s["hansweert"]["M2_amp_ok"] and not s["bath"]["M2_phase_ok"]
    assert s["vlissingen"]["rmse_ok"] is False and s["hansweert"]["rmse_ok"] is True
    assert s["bath"]["rmse_ok"] is None
    h = dash.headline(s)
    assert h["m2_ok"] == 1 and h["n_stations"] == 3
    assert h["m2_amp_med_abs_cm"] == 5.0 and h["m2_phase_med_abs_deg"] == 3.0
    assert h["rmse_vlissingen_m"] == 0.2 and h["rmse_hansweert_m"] == 0.1


def test_headline_without_constituents(tmp_path, monkeypatch):
    # runs shorter than a spring-neap cycle have RMSE only
    monkeypatch.setattr(dash, "FIG", tmp_path)
    _skill_csv(tmp_path, "run_y", [{"station_id": "vlissingen", "rmse_m": 0.3}])
    h = dash.headline(dash.run_skill("run_y"))
    assert "m2_ok" not in h and h["rmse_vlissingen_m"] == 0.3


def test_default_selection_uses_latest_complete_comparison(tmp_path, monkeypatch):
    monkeypatch.setattr(dash, "FIG", tmp_path)
    (tmp_path / "compare_run_a_vs_run_b").mkdir()
    (tmp_path / "compare_run_c_vs_run_gone").mkdir()  # run no longer in the master
    assert dash.default_selection(["run_a", "run_b", "run_c"]) == ["run_a", "run_b"]
    assert dash.default_selection(["run_c"]) == ["run_c"]


def test_inline_images_only_replaces_existing_png(tmp_path):
    (tmp_path / "a.png").write_bytes(b"\x89PNG")
    out = dash._inline_images({"x": ["a.png", "missing.png", "text"]}, tmp_path)
    assert out["x"][0].startswith("data:image/png;base64,")
    assert out["x"][1:] == ["missing.png", "text"]
