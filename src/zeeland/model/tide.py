"""Tide-only boundary water levels: FES constituents (FES2014 from master /boundary, or FES2022
from the data/model/tide cache, `tide_model` in the model config), via hatyan.

Water level (m NAP) = mean level of the point + astronomical tide. The mean level is the mean of
the GTSM total water level over the whole master period (2018-2023) at that point, so the
prediction sits on the same NAP datum as the observations without carrying surge.
Storm runs add the GTSM surge (`gtsm_surge`): mean level + FES2014 tide + GTSM non-tidal residual.
"""

from pathlib import Path

import hatyan
import numpy as np
import pandas as pd
import xarray as xr

# FES2014 names that hatyan spells differently; constituents hatyan lacks are left out.
RENAME = {"LA2": "LABDA2", "LAMBDA2": "LABDA2"}
MIN_CONSTITUENTS = 34  # FES2014 and FES2022 both deliver 34
TIDE_DIR = Path(__file__).resolve().parents[3] / "data" / "model" / "tide"
SETTINGS = {"nodalfactors": True, "xfac": False, "fu_alltimes": True, "source": "schureman"}


def components(amplitude: np.ndarray, phase: np.ndarray, names) -> pd.DataFrame:
    """hatyan component table (A in m, phi_deg Greenwich phase lag in UTC) for one point."""
    known = set(hatyan.get_const_list_hatyan("all_schureman"))
    index = [RENAME.get(str(n), str(n)) for n in names]
    df = pd.DataFrame({"A": amplitude, "phi_deg": phase}, index=index)
    df = df[df.index.isin(known)]
    df.attrs = {**SETTINGS, "tzone": "UTC"}
    return df


def fes_tide(boundary: xr.Dataset, times: pd.DatetimeIndex) -> xr.DataArray:
    """Astronomical tide (m, around 0) at every boundary point on UTC `times` (naive)."""
    utc = times.tz_localize("UTC")
    out = np.empty((times.size, boundary.sizes["bnd_point"]), dtype="float64")
    for p in range(boundary.sizes["bnd_point"]):
        comp = components(
            boundary["tide_amplitude"].values[p],
            boundary["tide_phase"].values[p],
            boundary["constituent"].values,
        )
        out[:, p] = hatyan.prediction(comp, times=utc)["values"].to_numpy()
    return xr.DataArray(
        out,
        dims=("time", "bnd_point"),
        coords={"time": times, "bnd_point": boundary["bnd_point"].values},
        attrs={"long_name": "FES2014 astronomical tide (hatyan prediction)", "units": "m"},
    )


def tide_only_levels(boundary: xr.Dataset, mean_level: xr.DataArray, start, end) -> xr.DataArray:
    """Mean level + FES2014 tide every 10 min on [start, end), m NAP, dims (time, bnd_point)."""
    times = pd.date_range(start, end, freq="10min", inclusive="left")
    wl = fes_tide(boundary, times) + mean_level.values[None, :]
    wl.attrs = {"long_name": "tide-only water level (mean level + FES2014)", "units": "m"}
    return wl


def gtsm_surge(boundary: xr.Dataset, start, end) -> xr.DataArray:
    """Non-tidal residual of the GTSM total water level at every boundary point on [start, end).

    GTSM's own tide comes from a hatyan analysis (constituent list "year", nodal factors) of
    hourly GTSM values over the calendar year of `start`; the residual is the 10-min total
    minus that prediction; gaps up to 1 h are filled linearly. The prediction includes the
    year's mean (A0), so the residual has
    zero mean over that year: surge only, no mean-level anomaly. `boundary` is the full master
    /boundary group (it needs the whole year).
    """
    year = pd.Timestamp(start).year
    times = pd.date_range(start, end, freq="10min", inclusive="left")
    wl = boundary["water_level"].sel(time=slice(f"{year}-01-01", f"{year}-12-31T23:59"))
    out = np.empty((times.size, boundary.sizes["bnd_point"]), dtype="float64")
    for p in range(boundary.sizes["bnd_point"]):
        series = wl.isel(bnd_point=p).to_series().dropna()
        hourly = series[series.index.minute == 0]
        ts = pd.DataFrame({"values": hourly.to_numpy()}, index=hourly.index.tz_localize("UTC"))
        comp = hatyan.analysis(ts, "year", **SETTINGS)
        tide = hatyan.prediction(comp, times=times.tz_localize("UTC"))["values"].to_numpy()
        residual = pd.Series(series.reindex(times).to_numpy() - tide, index=times)
        # GTSM has isolated missing 10-min values (up to 5 in a row in the storm windows);
        # the residual varies slowly, so gaps up to 1 h are filled linearly. Longer gaps stay
        # NaN and write_case refuses the window.
        out[:, p] = residual.interpolate("time", limit=6).bfill(limit=6).to_numpy()
    return xr.DataArray(
        out,
        dims=("time", "bnd_point"),
        coords={"time": times, "bnd_point": boundary["bnd_point"].values},
        attrs={"long_name": "GTSM non-tidal residual (total minus hatyan tide)", "units": "m"},
    )


def boundary_constituents(version: str, boundary: xr.Dataset) -> xr.Dataset:
    """FES `version` amplitude and phase at the boundary points of `boundary`.

    The master /boundary group holds FES2014 (its tide_amplitude long_name names the model);
    another version is extracted once from data/raw/fes/<version> and cached in
    data/model/tide/<version>_boundary.nc (keyed on the points, checked on reuse).
    """
    if boundary["tide_amplitude"].attrs.get("long_name", "").startswith(version.upper()):
        return boundary[["tide_amplitude", "tide_phase"]]
    from zeeland.master.harmonize import fes_constituents

    cache = TIDE_DIR / f"{version}_boundary.nc"
    lon, lat = boundary["lon"].values, boundary["lat"].values
    if cache.exists():
        with xr.open_dataset(cache) as c:
            c = c.load()
        if np.allclose(c["lon"], lon) and np.allclose(c["lat"], lat):
            return c[["tide_amplitude", "tide_phase"]]
    ds, history = fes_constituents(lon, lat, version)
    if ds.sizes["constituent"] < MIN_CONSTITUENTS:
        raise ValueError(
            f"{version}: only {ds.sizes['constituent']} constituents in data/raw/fes/{version} "
            f"(download incomplete?); need {MIN_CONSTITUENTS} like FES2014"
        )
    ds = ds.assign_coords(
        bnd_point=boundary["bnd_point"].values,
        lon=("bnd_point", lon),
        lat=("bnd_point", lat),
    )
    ds.attrs = {"history": "; ".join(history), "source": f"data/raw/fes/{version}"}
    TIDE_DIR.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(cache)
    return ds[["tide_amplitude", "tide_phase"]]


BOUNDARY_TEXT = {
    "tide": "tide only: FES2014 tide (hatyan prediction, nodal factors) at the master /boundary "
    "points + their mean GTSM water level 2018-2023, m NAP",
    "tide_surge": "tide + surge: FES2014 tide (hatyan prediction, nodal factors) at the master "
    "/boundary points + their mean GTSM water level 2018-2023 + GTSM non-tidal residual (GTSM "
    "total minus its own hatyan tide over the year), m NAP",
    "total": "master /boundary water_level (GTSM total water level, m NAP)",
}


def sea_levels(kind: str, window: xr.Dataset, total: xr.DataArray, start, end,
               tide_model: str = "fes2014") -> xr.DataArray:  # fmt: skip
    """Sea boundary water level (time x bnd_point, m NAP) of the given kind.

    window: master /boundary over the run window; total: its GTSM total water level with
    incomplete time steps dropped (`sfincs.boundary_series`). Model independent: used by the
    SFINCS and the D-Flow FM case writers.
    """
    from zeeland.master.io import open_master

    if kind in ("tide", "tide_surge"):
        full = open_master()["boundary"].to_dataset()
        tide = boundary_constituents(tide_model, full)
        window = window.drop_vars(["tide_amplitude", "tide_phase", "constituent"]).assign(
            tide_amplitude=tide["tide_amplitude"], tide_phase=tide["tide_phase"]
        )
        mean_level = full["water_level"].mean("time").load()
        wl = tide_only_levels(window, mean_level, start, end)
        if kind == "tide_surge":
            wl = wl + gtsm_surge(full, start, end)
            wl.attrs = {"long_name": "mean level + FES2014 tide + GTSM surge", "units": "m"}
        # the level helpers name FES2014 (the master version); label the version used
        wl.attrs["long_name"] = wl.attrs["long_name"].replace("FES2014", tide_model.upper())
    elif kind == "total":
        wl = total
    else:
        raise ValueError(f"boundary must be tide, tide_surge or total: {kind!r}")
    if np.isnan(wl.values).any():
        raise ValueError("boundary water level has gaps in the run window")
    return wl
