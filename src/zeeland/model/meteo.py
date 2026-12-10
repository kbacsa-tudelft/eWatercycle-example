"""Storm forcing for SFINCS: ERA5 wind and pressure, Scheldt discharge (from the master).

Wind and pressure go on a coarse regular grid in the model CRS (RD New), as SFINCS NetCDF
inputs (netamuamvfile, netampfile) in the layout HydroMT-SFINCS writes: dims (time, y, x),
y from north to south, time in minutes since tref, variables eastward_wind / northward_wind
(m/s) and barometric_pressure (Pa). SFINCS can fail on large meteo files, so the grid stays
close to the ERA5 resolution. ERA5 wind is relative to true north; it is turned to the RD grid
axes (grid north differs from true north by 1-2 degrees in Zeeland).

River discharge: the Scheldt at Schelle (computed, incl. tributaries; daily mean) enters at the
easternmost wet Western Scheldt cell of the domain, as a SFINCS point source (srcfile/disfile).
"""

from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
from pyproj import Transformer

METEO_RES_M = 10_000.0  # about the ERA5 spacing (0.25 deg) at 51.5 N
METEO_MARGIN_M = 10_000.0
RIVER_STATION = "schelle_calc"
WESTERN_SCHELDT_Y = (365_000.0, 385_000.0)  # RD y band of the Western Scheldt at its east end


def meteo_grid(x: np.ndarray, y: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Regular RD grid covering the model cell centres x, y plus a margin; y north to south."""
    x0, x1 = x.min() - METEO_MARGIN_M, x.max() + METEO_MARGIN_M
    y0, y1 = y.min() - METEO_MARGIN_M, y.max() + METEO_MARGIN_M
    gx = np.arange(x0, x1 + METEO_RES_M, METEO_RES_M)
    gy = np.arange(y1, y0 - METEO_RES_M, -METEO_RES_M)
    return gx, gy


def grid_axes(lon: np.ndarray, lat: np.ndarray, crs: str) -> tuple[np.ndarray, np.ndarray]:
    """Unit vectors (in grid x, y) of true east and true north at lon/lat points."""
    to_grid = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    d = 1e-4
    x, y = to_grid.transform(lon, lat)
    xe, ye = to_grid.transform(lon + d, lat)
    xn, yn = to_grid.transform(lon, lat + d)
    east = np.stack([xe - x, ye - y])
    north = np.stack([xn - x, yn - y])
    return east / np.linalg.norm(east, axis=0), north / np.linalg.norm(north, axis=0)


def meteo_on_grid(meteo: xr.Dataset, gx: np.ndarray, gy: np.ndarray, crs: str) -> xr.Dataset:
    """ERA5 (lat/lon) bilinearly interpolated to the RD grid, wind turned to grid axes."""
    xx, yy = np.meshgrid(gx, gy)
    lon, lat = Transformer.from_crs(crs, "EPSG:4326", always_xy=True).transform(xx, yy)
    pts = {
        "lon": xr.DataArray(lon, dims=("y", "x")),
        "lat": xr.DataArray(lat, dims=("y", "x")),
    }
    m = meteo.interp(pts, method="linear")
    names = ["eastward_wind", "northward_wind", "air_pressure_at_mean_sea_level"]
    if bool(m[names].to_array().isnull().any()):
        raise ValueError("meteo grid reaches outside the ERA5 coverage in the master")
    east, north = grid_axes(lon, lat, crs)
    u, v = m["eastward_wind"], m["northward_wind"]
    coords = {"time": m["time"].values, "y": gy, "x": gx}
    dims = ("time", "y", "x")
    return xr.Dataset(
        {
            "eastward_wind": (dims, (u * east[0] + v * north[0]).values.astype("float32")),
            "northward_wind": (dims, (u * east[1] + v * north[1]).values.astype("float32")),
            "barometric_pressure": (
                dims,
                m["air_pressure_at_mean_sea_level"].values.astype("float32"),
            ),
        },
        coords=coords,
    )


def write_meteo(ds: xr.Dataset, case: Path, tref: pd.Timestamp) -> dict:
    """Write the two SFINCS meteo files; returns the sfincs.inp keywords."""
    enc = {"time": {"units": f"minutes since {tref:%Y-%m-%d %H:%M:%S}", "dtype": "float64"}}
    for v in ("eastward_wind", "northward_wind", "barometric_pressure"):
        ds[v].attrs["units"] = "Pa" if v == "barometric_pressure" else "m s-1"
    ds[["eastward_wind", "northward_wind"]].to_netcdf(case / "sfincs_wind.nc", encoding=enc)
    ds[["barometric_pressure"]].to_netcdf(case / "sfincs_press.nc", encoding=enc)
    return {"netamuamvfile": "sfincs_wind.nc", "netampfile": "sfincs_press.nc", "baro": 1}


def river_cell(domain: xr.Dataset) -> tuple[float, float]:
    """Easternmost wet active cell in the Western Scheldt band: where the Scheldt enters."""
    act = (domain["active"].values == 1) & (domain["bed_level"].values < 0)
    yy, xx = np.meshgrid(domain["y"].values, domain["x"].values, indexing="ij")
    band = act & (yy >= WESTERN_SCHELDT_Y[0]) & (yy <= WESTERN_SCHELDT_Y[1])
    i = np.argmax(np.where(band, xx, -np.inf))
    return float(xx.flat[i]), float(yy.flat[i])


def write_discharge(
    discharge: xr.Dataset, domain: xr.Dataset, case: Path, tref: pd.Timestamp, end
) -> dict:
    """Daily Scheldt discharge as a point source, hourly linear, on [tref, end)."""
    ids = list(map(str, discharge["station_id"].values))
    q = discharge["water_volume_transport_in_river_channel"].isel(station=ids.index(RIVER_STATION))
    q = q.to_series().dropna()
    times = pd.date_range(tref, end, freq="1h", inclusive="left")
    full = q.reindex(q.index.union(times)).interpolate("time").ffill().bfill()
    x, y = river_cell(domain)
    (case / "sfincs.src").write_text(f'{x:.1f} {y:.1f} "scheldt_schelle"\n')
    seconds = (times - tref).total_seconds().to_numpy()
    np.savetxt(case / "sfincs.dis", np.c_[seconds, full.reindex(times).to_numpy()], fmt="%.2f")
    return {"srcfile": "sfincs.src", "disfile": "sfincs.dis"}
