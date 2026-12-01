import numpy as np
import pandas as pd
import rasterio
import xarray as xr
from affine import Affine
from rasterio.warp import Resampling

from zeeland.model import bathymetry as bm

EXTENT = {"xmin": 0, "ymin": 0, "xmax": 200, "ymax": 100}


def test_grid_geometry():
    g = bm.Grid(EXTENT, 50, "EPSG:28992")
    assert (g.width, g.height) == (4, 2)
    x, y = g.centres()
    assert (x[0, 0], y[0, 0]) == (25.0, 75.0)  # north-up: first row is the top
    assert (x[-1, -1], y[-1, -1]) == (175.0, 25.0)


def test_warp_into_averages_and_never_overwrites():
    g = bm.Grid(EXTENT, 50, "EPSG:28992")
    dst = g.empty()
    dst[0, 0] = -99.0  # already filled by a higher-priority source
    src = np.arange(40 * 20, dtype="float32").reshape(20, 40)  # 5 m cells over the whole grid
    bm.warp_into(g, dst, src, Affine(5, 0, 0, 0, -5, 100), g.crs, Resampling.average)
    assert dst[0, 0] == -99.0
    assert dst[0, 1] == src[0:10, 10:20].mean()
    assert dst[1, 3] == src[10:20, 30:40].mean()


def test_warp_into_partial_tile_leaves_rest_nan():
    g = bm.Grid(EXTENT, 50, "EPSG:28992")
    dst = g.empty()
    bm.warp_into(g, dst, np.ones((10, 10)), Affine(5, 0, 100, 0, -5, 50), g.crs, Resampling.average)
    assert np.isnan(dst[0]).all()
    assert dst[1, 2] == 1.0 and np.isnan(dst[1, [0, 1, 3]]).all()


def _raw(tmp_path):
    raw = tmp_path / "raw"
    # vaklodingen: 20 m cells, y ascending as in the real files; cells (0, 0)..(1, 1) of the grid
    x = np.arange(10, 100, 20.0)
    y = np.arange(10, 100, 20.0)
    z = np.full((3, y.size, x.size), np.nan)
    z[0] = -5.0  # 1990: ignored (before min year)
    z[1, :, :2] = -8.0  # 2010: west part only
    z[2, :, :1] = -9.0  # 2020: westernmost column
    (raw / "vaklodingen").mkdir(parents=True)
    xr.Dataset(
        {"z": (("time", "y", "x"), z)},
        coords={"time": pd.to_datetime(["1990-01-01", "2010-01-01", "2020-01-01"]), "y": y, "x": x},
    ).to_netcdf(raw / "vaklodingen" / "tile.nc")
    # AHN: 5 m land over the whole grid at +2 m
    (raw / "ahn").mkdir()
    with rasterio.open(
        raw / "ahn" / "t.tif", "w", driver="GTiff", width=40, height=20, count=1,
        dtype="float32", crs="EPSG:28992", transform=Affine(5, 0, 0, 0, -5, 100), nodata=-9999,
    ) as dst:  # fmt: skip
        a = np.full((20, 40), 2.0, dtype="float32")
        a[:, 20:] = -9999  # eastern half has no AHN (water)
        dst.write(a, 1)
    return raw


def test_vaklodingen_latest_since_min_year(tmp_path):
    g = bm.Grid(EXTENT, 50, "EPSG:28992")
    z, year = bm.vaklodingen(g, 2000, _raw(tmp_path))
    assert np.isnan(z[:, 2:]).all()  # tile ends at x=100; the 1990 survey is ignored
    assert -9.0 <= z[0, 0] <= -8.0 and year[0, 0] == 2020


def test_ahn_needs_min_valid_fraction(tmp_path):
    g = bm.Grid(EXTENT, 50, "EPSG:28992")
    z = bm.ahn(g, 0.5, _raw(tmp_path))
    assert (z[:, :2] == 2.0).all() and np.isnan(z[:, 2:]).all()


def test_emodnet_lat_to_nap_sign():
    # NAP lies above LAT, so a depth relative to LAT is deeper relative to NAP
    z_lat, nap_above_lat = np.float32(-10.0), np.float32(2.5)
    assert z_lat - nap_above_lat == -12.5


def test_warp_into_ignores_source_outside_grid():
    g = bm.Grid(EXTENT, 50, "EPSG:28992")
    dst = g.empty()
    bm.warp_into(g, dst, np.ones((10, 10)), Affine(5, 0, 500, 0, -5, 50), g.crs, Resampling.average)
    assert np.isnan(dst).all()
