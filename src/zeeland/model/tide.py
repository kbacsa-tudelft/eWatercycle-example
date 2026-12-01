"""Tide-only boundary water levels: FES2014 constituents from master /boundary, via hatyan.

Water level (m NAP) = mean level of the point + astronomical tide. The mean level is the mean of
the GTSM total water level over the whole master period (2018-2023) at that point, so the
prediction sits on the same NAP datum as the observations without carrying surge.
"""

import hatyan
import numpy as np
import pandas as pd
import xarray as xr

# FES2014 names that hatyan spells differently; constituents hatyan lacks are left out.
RENAME = {"LA2": "LABDA2"}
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
