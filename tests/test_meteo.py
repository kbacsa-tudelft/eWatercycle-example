import numpy as np
import pandas as pd
import xarray as xr

from zeeland.model.meteo import (
    grid_axes,
    meteo_grid,
    meteo_on_grid,
    river_cell,
    write_discharge,
)
from zeeland.model.tide import gtsm_surge

RD = "EPSG:28992"


def test_meteo_grid_covers_domain_north_to_south():
    gx, gy = meteo_grid(np.array([0.0, 50_000.0]), np.array([350_000.0, 420_000.0]))
    assert gx[0] <= -10_000 and gx[-1] >= 60_000
    assert gy[0] >= 430_000 and gy[-1] <= 340_000 and np.all(np.diff(gy) < 0)


def test_grid_axes_rotation_is_small_and_signed():
    # west of the RD central meridian (5.39 E) grid north points slightly west of true north,
    # so true north has a positive grid-x component there
    east, north = grid_axes(np.array([3.6]), np.array([51.5]), RD)
    assert np.allclose(np.hypot(*east), 1) and np.allclose(np.hypot(*north), 1)
    angle = np.degrees(np.arctan2(north[0], north[1]))[0]
    assert -3 < angle < 0 or 0 < angle < 3
    assert abs(east[0][0] - 1) < 1e-3


def test_meteo_on_grid_constant_field():
    t = pd.date_range("2023-12-21", periods=3, freq="1h")
    lat, lon = np.arange(50.0, 53.01, 0.25), np.arange(1.5, 5.51, 0.25)
    shape = (t.size, lat.size, lon.size)
    era5 = xr.Dataset(
        {
            "eastward_wind": (("time", "lat", "lon"), np.full(shape, 10.0)),
            "northward_wind": (("time", "lat", "lon"), np.zeros(shape)),
            "air_pressure_at_mean_sea_level": (("time", "lat", "lon"), np.full(shape, 99000.0)),
        },
        coords={"time": t, "lat": lat, "lon": lon},
    )
    gx, gy = meteo_grid(np.array([0.0, 50_000.0]), np.array([360_000.0, 410_000.0]))
    m = meteo_on_grid(era5, gx, gy, RD)
    assert m["barometric_pressure"].dims == ("time", "y", "x")
    assert np.allclose(m["barometric_pressure"], 99000.0)
    speed = np.hypot(m["eastward_wind"], m["northward_wind"])
    assert np.allclose(speed, 10.0, atol=1e-3)  # rotation keeps the speed
    assert float(abs(m["northward_wind"]).max()) < 10 * np.sin(np.radians(3))


def _domain():
    x = np.arange(0.0, 1000.0, 200.0)
    y = np.arange(380_800.0, 379_000.0, -200.0)  # north to south, inside the Scheldt band
    active = np.ones((y.size, x.size), int)
    bed = np.full((y.size, x.size), -5.0)
    bed[:, -1] = 2.0  # dry land in the east column
    return xr.Dataset(
        {"active": (("y", "x"), active), "bed_level": (("y", "x"), bed)},
        coords={"x": x, "y": y},
    )


def test_river_cell_is_easternmost_wet_cell():
    x, _ = river_cell(_domain())
    assert x == 600.0


def test_write_discharge_interpolates_daily_to_hourly(tmp_path):
    days = pd.date_range("2023-12-20", periods=3, freq="1D")
    q = xr.Dataset(
        {"water_volume_transport_in_river_channel": (("station", "time"), [[0, 100, 200]])},
        coords={"station_id": ("station", ["schelle_calc"]), "time": days},
    )
    tref = pd.Timestamp("2023-12-20")
    keys = write_discharge(q, _domain(), tmp_path, tref, "2023-12-21")
    assert keys == {"srcfile": "sfincs.src", "disfile": "sfincs.dis"}
    dis = np.loadtxt(tmp_path / "sfincs.dis")
    assert dis.shape == (24, 2) and dis[0, 0] == 0 and dis[12, 0] == 12 * 3600
    assert np.isclose(dis[12, 1], 50.0)


def test_gtsm_surge_recovers_residual():
    # a year of 10-min GTSM-like data: mean + M2 + S2 + a 1-day 0.5 m surge bump
    t = pd.date_range("2023-01-01", "2023-12-31 23:50", freq="10min")
    h = (t - t[0]).total_seconds().to_numpy() / 3600
    tide = 1.5 * np.cos(np.radians(28.984104 * h - 40)) + 0.4 * np.cos(np.radians(30.0 * h - 90))
    bump = 0.5 * np.exp(-(((t - pd.Timestamp("2023-12-21 12:00")) / pd.Timedelta("6h")) ** 2))
    wl = 0.05 + tide + np.asarray(bump)
    gap = t.get_loc(pd.Timestamp("2023-12-21 12:00"))
    wl[gap : gap + 3] = np.nan  # 30-min gap at the surge peak: filled from the residual
    b = xr.Dataset(
        {"water_level": (("bnd_point", "time"), wl[None, :])},
        coords={"time": t, "bnd_point": [0]},
    )
    s = gtsm_surge(b, "2023-12-20", "2023-12-23").isel(bnd_point=0).to_series()
    expected = pd.Series(np.asarray(bump), index=t).reindex(s.index)
    assert (s - expected).abs().max() < 0.03
    assert abs(s.max() - 0.5) < 0.03
