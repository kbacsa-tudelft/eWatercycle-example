import pytest

# eWaterCycle needs esmpy, which comes from the ESMF source build (scripts/build_esmf.sh) and is
# not in requirements.lock, so CI skips these tests.
pytest.importorskip(
    "ewatercycle.base.model", reason="eWaterCycle needs esmpy (ESMF build)", exc_type=ImportError
)

from ewatercycle.base.parameter_set import ParameterSet  # noqa: E402

from zeeland.plugin.sfincs import Sfincs, read_inp, write_inp  # noqa: E402


def _case(tmp_path):
    case = tmp_path / "case"
    case.mkdir()
    for name in ("sfincs.dep", "sfincs.msk", "sfincs_map.nc"):
        (case / name).write_text("x\n")
    write_inp(
        case / "sfincs.inp",
        {
            "tref": "20190301 000000",
            "tstart": "20190301 000000",
            "tstop": "20190309 000000",
            "depfile": "sfincs.dep",
            "mskfile": "sfincs.msk",
        },
    )
    ps = ParameterSet(name="t", directory=case, config="sfincs.inp", target_model="sfincs")
    model = Sfincs(parameter_set=ps)
    model._cfg_dir = tmp_path / "cfg"
    model._cfg_dir.mkdir()
    return model


def test_cfg_file_copies_inputs_only_and_sets_times(tmp_path):
    model = _case(tmp_path)
    cfg = model._make_cfg_file(end_time="2019-03-02T00:00:00Z")
    inp = read_inp(cfg)
    assert inp["tstop"] == "20190302 000000" and inp["tstart"] == "20190301 000000"
    assert sorted(p.name for p in model._cfg_dir.iterdir()) == [
        "sfincs.dep",
        "sfincs.inp",
        "sfincs.msk",
    ]  # outputs of earlier runs (sfincs_map.nc) are not copied


def test_cfg_file_rejects_start_before_tref(tmp_path):
    with pytest.raises(ValueError, match="before tref"):
        _case(tmp_path)._make_cfg_file(start_time="2019-02-28T00:00:00")
