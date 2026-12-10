import numpy as np
import pandas as pd
import pytest
import xarray as xr

from zeeland.master import build, harmonize, io, qc

QC = {"spike_m": 0.5, "spike_window": 7, "flat_steps": 12, "valid_range": (-6.0, 7.0)}


def test_roles_exclusive():
    assert build.check_roles({"a": "validation", "b": ["forcing"]}) == {
        "a": "validation",
        "b": "forcing",
    }
    with pytest.raises(ValueError, match="both"):
        build.check_roles({"a": ["forcing", "validation"]})
    with pytest.raises(ValueError, match="exactly one role"):
        build.check_roles({"a": "calibration"})


def test_flags_never_change_values_and_follow_precedence():
    t = np.arange(200)
    level = pd.Series(2.0 * np.sin(2 * np.pi * t / 74.5))  # M2-like at 10-min steps
    level[50] += 1.5  # spike
    level[100:115] = 0.3  # flat line, 15 steps
    level[150] = 9.0  # out of range
    level[160:163] = np.nan  # gap
    estimated = pd.Series(False, index=level.index)
    estimated[[10, 160]] = True
    before = level.copy()
    flags = qc.flag_series(level, interpolated=estimated, **QC)
    pd.testing.assert_series_equal(level, before)
    f = qc.FLAGS
    assert flags[50] == f["suspect"]
    assert (flags[100:115] == f["suspect"]).all()
    assert flags[150] == f["bad"]
    assert (flags[160:163] == f["missing"]).all()  # missing wins over interpolated
    assert flags[10] == f["interpolated"]
    assert flags[30] == f["good"]


def test_boundary_points_spacing_and_vertices():
    lon, lat = harmonize.boundary_points([[2.5, 51.1], [2.5, 52.0], [4.05, 52.0]], 10.0)
    assert (lon[0], lat[0]) == (2.5, 51.1) and (lon[-1], lat[-1]) == (4.05, 52.0)
    assert np.any((lon == 2.5) & (lat == 52.0))
    from pyproj import Geod

    d = Geod(ellps="WGS84").inv(lon[:-1], lat[:-1], lon[1:], lat[1:])[2] / 1000
    assert d.max() <= 10.0 + 1e-6 and d.min() > 5.0


@pytest.fixture
def master(tmp_path):
    time = pd.date_range("2018-01-01", periods=6, freq="10min")
    stations = xr.Dataset(
        {
            "water_level": (("station", "time"), np.arange(12, dtype="float32").reshape(2, 6)),
            "role": (("station",), np.array(["validation", "forcing"])),
        },
        coords={"station_id": (("station",), np.array(["a", "b"])), "time": time},
    )
    meteo = xr.Dataset(
        {"msl": (("time",), np.full(6, 1e5, dtype="float32"))}, coords={"time": time}
    )
    tree = xr.DataTree.from_dict(
        {
            "/": xr.Dataset(attrs={"version": "0.0.1"}),
            "/stations": stations,
            "/boundary": meteo,
            "/meteo": meteo,
            "/discharge": meteo,
            "/runs": xr.Dataset(),
        }
    )
    path = tmp_path / "master.zarr"
    build.write(tree, path)
    return path


def test_write_run_round_trip_and_guards(master):
    before = io.open_master(master)["stations"].to_dataset().load()
    checksum = io.group_checksum("stations", master)
    run = xr.Dataset({"water_level": (("time",), np.ones(3))})
    assert io.write_run("run_20260101_001", run, {"model": "dummy"}, master) == (
        "/runs/run_20260101_001"
    )

    tree = io.open_master(master)
    out = tree["runs/run_20260101_001"].to_dataset()
    np.testing.assert_array_equal(out["water_level"].values, np.ones(3))
    assert out.attrs["master_version"] == "0.0.1" and out.attrs["model"] == "dummy"
    xr.testing.assert_identical(tree["stations"].to_dataset().load(), before)
    assert io.group_checksum("stations", master) == checksum

    with pytest.raises(FileExistsError):
        io.write_run("run_20260101_001", run, {}, master)
    for bad in ("stations", "../stations", "run_1", "runs/run_20260101_002"):
        with pytest.raises(ValueError):
            io.write_run(bad, run, {}, master)
    with pytest.raises(RuntimeError, match="holds runs"):
        build.write(tree, master)


def test_reader_roles_and_window(master):
    assert list(io.validation_stations(master)["station_id"].values) == ["a"]
    w = io.forcing_window("2018-01-01 00:10", "2018-01-01 00:40", master)
    assert list(w["stations"]["station_id"].values) == ["b"]
    assert w["meteo"].sizes["time"] == 3
    assert w.attrs["version"] == "0.0.1"
