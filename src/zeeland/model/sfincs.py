"""SFINCS model inputs from the model domain and the master dataset (temporary placeholder model).

SFINCS stands in for D-Flow FM until a Deltares build is available (see decision log). The case
uses the regular 200 m domain grid (data/model/domain/domain_200m.nc) and is forced at the open
boundary from the master `/boundary` group, either tide only (`boundary: tide`, FES2014 tide on
the point's mean level, see zeeland.model.tide) or total water level (`boundary: total`, GTSM).

Usage: python -m zeeland.model.sfincs --start 2019-03-01 --days 7 --case runs/sfincs_case
The case is run through eWaterCycle with `zeeland.model.sfincs_run`.
"""

import argparse
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
from pyproj import Transformer

from zeeland.ingest.common import REPO_ROOT
from zeeland.master.io import forcing_window, open_master, validation_stations
from zeeland.model.bathymetry import load_config
from zeeland.model.tide import tide_only_levels

DOMAIN = REPO_ROOT / "data" / "model" / "domain" / "domain_200m.nc"


def grid_inputs(domain: xr.Dataset) -> tuple[dict, np.ndarray, np.ndarray]:
    """Grid keywords, bed level and mask with row 0 = south (SFINCS order from y0 upwards)."""
    x, y = domain["x"].values, domain["y"].values
    res = float(domain.attrs["resolution_m"])
    if not (np.allclose(np.diff(x), res) and np.allclose(np.diff(y), -res)):
        raise ValueError("domain must be north-up with regular cells of resolution_m")
    active = domain["active"].values.astype(bool)
    mask = np.where(domain["boundary"].values == 1, 2, active.astype(int))[::-1]
    bed = np.where(active, domain["bed_level"].values, 0.0)[::-1]
    keys = {
        "mmax": x.size,
        "nmax": y.size,
        "dx": res,
        "dy": res,
        "x0": float(x[0]) - res / 2,
        "y0": float(y[-1]) - res / 2,
        "rotation": 0,
    }
    return keys, bed, mask


def boundary_series(boundary: xr.Dataset, crs: str, max_gap: str = "1h"):
    """Boundary points in model coordinates and their water levels.

    Time steps where any point is missing are dropped (SFINCS interpolates linearly between the
    remaining times); fails if that leaves a gap longer than `max_gap`.
    """
    to_model = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    bx, by = to_model.transform(boundary["lon"].values, boundary["lat"].values)
    wl = boundary["water_level"].transpose("time", "bnd_point")
    wl = wl.isel(time=wl.notnull().all("bnd_point").values)
    gaps = np.diff(wl["time"].values)
    if gaps.size == 0 or gaps.max() > pd.Timedelta(max_gap):
        raise ValueError(f"boundary water level has gaps longer than {max_gap}")
    return np.c_[bx, by], wl


def obs_points(domain: xr.Dataset, x, y, max_bed: float) -> tuple[np.ndarray, np.ndarray]:
    """Centre of the nearest active cell with bed level below `max_bed` (m NAP) per station.

    Keeps observation points out of cells that dry at low water (spec: nearest wet cell).
    """
    xx, yy = np.meshgrid(domain["x"].values, domain["y"].values)
    ok = (domain["active"].values == 1) & (domain["bed_level"].values < max_bed)
    cx, cy = xx[ok], yy[ok]
    i = (
        (cx[None, :] - np.asarray(x)[:, None]) ** 2 + (cy[None, :] - np.asarray(y)[:, None]) ** 2
    ).argmin(1)
    return cx[i], cy[i]


# Which sea boundary a case was written with, read back for the run provenance.
BOUNDARY_FILE = "boundary.txt"
BOUNDARY_TEXT = {
    "tide": "tide only: FES2014 tide (hatyan prediction, nodal factors) at the master /boundary "
    "points + their mean GTSM water level 2018-2023, m NAP",
    "total": "master /boundary water_level (GTSM total water level, m NAP)",
}


def write_case(case: Path, start: str, end: str, sfincs_cfg: dict, crs: str) -> dict:
    """Write a SFINCS case for [start, end) into `case`. Returns the sfincs.inp keywords."""
    case.mkdir(parents=True, exist_ok=True)
    with xr.open_dataset(DOMAIN) as domain:
        domain = domain.load()
    keys, bed, mask = grid_inputs(domain)
    np.savetxt(case / "sfincs.dep", bed, fmt="%.3f")
    np.savetxt(case / "sfincs.msk", mask, fmt="%d")

    forcing = forcing_window(start, end)["boundary"].to_dataset()
    points, wl = boundary_series(forcing, crs)
    if sfincs_cfg["boundary"] == "tide":
        mean_level = open_master()["boundary"]["water_level"].mean("time").load()
        wl = tide_only_levels(forcing, mean_level, start, end)
    elif sfincs_cfg["boundary"] != "total":
        raise ValueError(f"sfincs.boundary must be 'tide' or 'total': {sfincs_cfg['boundary']!r}")
    np.savetxt(case / "sfincs.bnd", points, fmt="%.1f")
    tref = pd.Timestamp(start)
    seconds = (pd.DatetimeIndex(wl["time"].values) - tref).total_seconds().to_numpy()
    np.savetxt(case / "sfincs.bzs", np.c_[seconds, wl.values], fmt="%.4f")

    st = validation_stations()
    ox, oy = obs_points(domain, st["x_rd"].values, st["y_rd"].values, sfincs_cfg["obs_max_bed"])
    (case / "sfincs.obs").write_text(
        "".join(
            f'{x:.1f} {y:.1f} "{name}"\n'
            for x, y, name in zip(ox, oy, st["station_id"].values, strict=True)
        )
    )
    fmt = "%Y%m%d %H%M%S"
    inp = {
        **keys,
        "tref": tref.strftime(fmt),
        "tstart": tref.strftime(fmt),
        "tstop": (pd.Timestamp(end) - pd.Timedelta("10min")).strftime(fmt),
        "inputformat": "asc",
        "outputformat": "net",
        "depfile": "sfincs.dep",
        "mskfile": "sfincs.msk",
        "bndfile": "sfincs.bnd",
        "bzsfile": "sfincs.bzs",
        "obsfile": "sfincs.obs",
        **sfincs_cfg["parameters"],
    }
    (case / "sfincs.inp").write_text("".join(f"{k:<16}= {v}\n" for k, v in inp.items()))
    (case / BOUNDARY_FILE).write_text(BOUNDARY_TEXT[sfincs_cfg["boundary"]] + "\n")
    return inp


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", required=True)
    parser.add_argument("--days", type=float, default=7)
    parser.add_argument("--case", type=Path, required=True)
    args = parser.parse_args()
    cfg = load_config()
    end = str(pd.Timestamp(args.start) + pd.Timedelta(days=args.days))
    write_case(args.case, args.start, end, cfg["sfincs"], cfg["crs"])


if __name__ == "__main__":
    main()
