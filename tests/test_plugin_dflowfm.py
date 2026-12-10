import pytest

# eWaterCycle needs esmpy, which comes from the ESMF source build (scripts/build_esmf.sh) and is
# not in requirements.lock, so CI skips these tests.
pytest.importorskip(
    "ewatercycle.base.model", reason="eWaterCycle needs esmpy (ESMF build)", exc_type=ImportError
)

from ewatercycle.base.parameter_set import ParameterSet  # noqa: E402

from zeeland.plugin.dflowfm import DflowFM, read_mdu_value, set_mdu_value  # noqa: E402

MDU = """[time]
refDate                 = 20190301 # Reference date [yyyymmdd].
tUnit                   = S        # Time units in MDU [D, H, M or S].
tStart                  = 0.0      # Start time w.r.t. RefDate [TUnit].
tStop                   = 691200.0 # Stop time w.r.t. RefDate [TUnit].
"""


def test_mdu_values_keep_layout():
    assert read_mdu_value(MDU, "tstop") == "691200.0"
    out = set_mdu_value(MDU, "tStop", "86400.0")
    assert "tStop                   = 86400.0 # Stop time w.r.t. RefDate [TUnit].\n" in out
    assert out.count("\n") == MDU.count("\n")
    with pytest.raises(KeyError):
        set_mdu_value(MDU, "tZone", "0")


def _model(tmp_path):
    case = tmp_path / "case"
    (case / "output").mkdir(parents=True)
    (case / "zeeland.mdu").write_text(MDU)
    for name in ("zeeland_net.nc", "sea.pli", "zeeland.cache"):
        (case / name).write_text("x\n")
    (case / "output" / "zeeland_his.nc").write_text("x\n")
    ps = ParameterSet(name="t", directory=case, config="zeeland.mdu", target_model="dflowfm")
    model = DflowFM(parameter_set=ps)
    model._cfg_dir = tmp_path / "cfg"
    model._cfg_dir.mkdir()
    return model


def test_cfg_file_copies_case_files_and_sets_times(tmp_path):
    model = _model(tmp_path)
    cfg = model._make_cfg_file(start_time="2019-03-02T00:00:00Z", end_time="2019-03-04T12:00:00")
    text = cfg.read_text()
    assert read_mdu_value(text, "tStart") == "86400.0"
    assert read_mdu_value(text, "tStop") == "302400.0"
    assert sorted(p.name for p in model._cfg_dir.iterdir()) == [
        "sea.pli",
        "zeeland.mdu",
        "zeeland_net.nc",
    ]  # no earlier output, no grid cache


def test_cfg_file_rejects_start_before_refdate(tmp_path):
    with pytest.raises(ValueError, match="before RefDate"):
        _model(tmp_path)._make_cfg_file(start_time="2019-02-28T00:00:00")
