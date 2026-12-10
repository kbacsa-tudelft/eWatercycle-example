"""Tests for the D-Flow FM run helpers (no container)."""

import numpy as np
import pandas as pd
import pytest
import xarray as xr

pytest.importorskip(
    "ewatercycle.base.model", reason="eWaterCycle needs esmpy (ESMF build)", exc_type=ImportError
)

from zeeland.model.dflowfm_run import BarrierControl, BoundaryFeed  # noqa: E402


def test_boundary_feed_interpolates_in_time_and_along_the_line(tmp_path):
    (tmp_path / "zeeland.mdu").write_text("refDate = 20190301\ntUnit = S\n")
    (tmp_path / "sea.pli").write_text("sea\n2 2\n0.0 0.0\n0.0 1000.0\n")
    times = pd.date_range("2019-03-01", periods=3, freq="10min")
    wl = xr.DataArray([[0.0, 1.0], [1.0, 3.0], [2.0, 5.0]], dims=("time", "bnd_point"),
                      coords={"time": times})  # fmt: skip
    wl.rename("water_level").to_dataset().to_netcdf(tmp_path / "sea_levels.nc")
    ghost = np.array([[-50.0, 0.0], [-50.0, 250.0], [-50.0, 1000.0]])
    feed = BoundaryFeed(tmp_path, ghost)
    # at t = 300 s: point 0 = 0.5, point 1 = 2.0; along the line: 0.5, 0.875, 2.0
    np.testing.assert_allclose(feed(300.0), [0.5, 0.875, 2.0])
    with pytest.raises(ValueError, match="do not cover"):
        feed(1300.0)


class FakeModel:
    def __init__(self):
        self.set = {}

    def set_raw(self, name, value):
        self.set[name] = value


def test_barrier_closes_on_forecast_and_reopens_when_head_reverses():
    ref = pd.Timestamp("2020-02-10")
    obs = pd.Series([1.0, 2.0, 3.2, 2.0], index=ref + pd.to_timedelta([0, 1, 4, 6], unit="h"))
    ctl = BarrierControl(ref, -7.17, {"hammen": 0.8, "schaar": 1.0, "roompot": 1.0},
                         obs=obs, criterion=3.0)  # fmt: skip
    m = FakeModel()
    ctl.step(m, 0.0, outside=1.0, inside=0.5)  # peak 3.2 m at 4 h: not within 3 h yet
    assert not ctl.closed and not m.set
    ctl.step(m, 3600.0, outside=2.0, inside=1.0)  # now within 3 h: close
    assert ctl.closed
    assert m.set["generalstructures/osk_roompot/GateLowerEdgeLevel"] == -7.17
    ctl.step(m, 5 * 3600.0, outside=2.5, inside=1.2)  # outside still higher: stays closed
    assert ctl.closed
    ctl.step(m, 7 * 3600.0, outside=1.0, inside=1.1)  # head reversed: open again
    assert not ctl.closed
    assert m.set["generalstructures/osk_hammen/GateLowerEdgeLevel"] == 0.8
    assert ctl.events == [{"closed": "2020-02-10 01:00:00", "opened": "2020-02-10 07:00:00"}]
