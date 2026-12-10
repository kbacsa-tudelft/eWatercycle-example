"""Run a SFINCS case through eWaterCycle, sample the validation gauges, and store the run.

Exchanges with the model every 10 min of model time (spec section 3): advance to the next
10-min mark, then read `zs` at the validation-station cells. Checks the values read through
eWaterCycle against the model's own history output (sfincs_his.nc in the run directory) and
optionally writes the run to the master /runs group.

Usage: python -m zeeland.model.sfincs_run --case runs/sfincs_stageA --out runs/<run_id>
           [--write <run_id>]
"""

import argparse
import hashlib
import json
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
from ewatercycle.base.parameter_set import ParameterSet

from zeeland.ingest.common import REPO_ROOT
from zeeland.master.io import open_master, validation_stations, write_run
from zeeland.model.sfincs import BOUNDARY_FILE
from zeeland.plugin.sfincs import BMI_IMAGE, TIME_FMT, Sfincs, read_inp

DT_EXCHANGE = 600.0  # s
# Stage C tolerance for SFINCS (decision log): eWaterCycle samples vs the model's own history
# output after the spin-up. Looser than the spec's 1e-6 m because one BMI update can span two
# internal steps; during the first hours from a flat start the gap reaches ~2 cm.
TOLERANCE_M = 0.01


def run(case: Path, out: Path, cpuset: str | None = None) -> xr.Dataset:
    """Run `case` through eWaterCycle; water level at the validation stations every 10 min."""
    ps = ParameterSet(
        name=case.name, directory=case.resolve(), config="sfincs.inp", target_model="sfincs"
    )
    model = Sfincs(parameter_set=ps, cpuset=cpuset)
    cfg_file, cfg_dir = model.setup(cfg_dir=str(out.resolve()))
    model.initialize(cfg_file)
    st = validation_stations()
    obs = np.loadtxt(case / "sfincs.obs", usecols=(0, 1))  # wet cells chosen by the case writer
    idx = model.cell_indices(obs[:, 0], obs[:, 1])
    marks, times, levels = [], [], []
    start = time.time()
    try:
        while model.time < model.end_time:
            target = (np.floor(model.time / DT_EXCHANGE + 1e-9) + 1) * DT_EXCHANGE
            while model.time < target - 1e-6:
                model.update()
            marks.append(target)
            times.append(model.time)
            # The 2023 SFINCS BMI server segfaults in get_value_at_indices: read the field
            # (~0.8 MB) and index here.
            levels.append(model.get_value("zs")[idx])
    finally:
        model.finalize()
    elapsed = time.time() - start
    tref = pd.to_datetime(read_inp(Path(cfg_file))["tref"], format=TIME_FMT)
    ds = xr.Dataset(
        {
            "water_level": (
                ("station", "time"),
                np.array(levels).T.astype("float32"),
                {
                    "standard_name": "sea_surface_height_above_geopotential_datum",
                    "long_name": "SFINCS water level in the cell nearest the station",
                    "units": "m",
                    "datum": "NAP",
                },
            ),
            "model_time": (("time",), np.array(times), {"long_name": "model time", "units": "s"}),
        },
        coords={
            # Labelled with the 10-min mark; model_time is the (slightly later) model time read.
            "time": tref + pd.to_timedelta(marks, unit="s"),
            "station_id": ("station", st["station_id"].values),
            "x_rd": ("station", st["x_rd"].values),
            "y_rd": ("station", st["y_rd"].values),
            "x_model": ("station", obs[:, 0]),
            "y_model": ("station", obs[:, 1]),
            "cell_index": ("station", idx),
        },
    )
    ds.attrs["wall_clock_s"] = round(elapsed, 1)
    return ds


def container_stopped(image: str = BMI_IMAGE) -> bool:
    out = subprocess.run(
        ["docker", "ps", "-q", "--filter", f"ancestor={image}"], capture_output=True, text=True
    )
    return out.stdout.strip() == ""


def max_diff_to_his(ds: xr.Dataset, run_dir: Path, after=None) -> float:
    """Largest |eWaterCycle sample - model history output| over common times (from `after`,
    e.g. the end of the spin-up) and all stations."""
    with xr.open_dataset(run_dir / "sfincs_his.nc") as his:
        zs = his["point_zs"].load().transpose("stations", "time")
    common, i_ewc, i_his = np.intersect1d(ds["time"].values, zs["time"].values, True, True)
    if after is not None:
        keep = common >= np.datetime64(pd.Timestamp(after))
        common, i_ewc, i_his = common[keep], i_ewc[keep], i_his[keep]
    if common.size == 0:
        raise ValueError("no common output times with sfincs_his.nc")
    return float(np.abs(ds["water_level"].values[:, i_ewc] - zs.values[:, i_his]).max())


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def boundary_text(case: Path) -> str:
    """The sea boundary the case was written with (write_case records it)."""
    f = case / BOUNDARY_FILE
    return f.read_text().strip() if f.exists() else "unknown (case written before boundary.txt)"


def provenance(case: Path) -> dict:
    inp = read_inp(case / "sfincs.inp")
    files = ["sfincs.inp"] + [v for k, v in inp.items() if k.endswith("file")]
    image = subprocess.run(
        ["docker", "image", "inspect", "--format", "{{index .RepoDigests 0}}", BMI_IMAGE],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    git = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "describe", "--always", "--dirty"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    return {
        "model": "SFINCS v2.0.2 (temporary placeholder for D-Flow FM)",
        "model_image": image,
        "plugin": "zeeland.plugin.sfincs.Sfincs",
        "git_commit": git,
        "input_sha256": json.dumps({f: sha256(case / f) for f in files}),
        "forcing_window": f"{inp['tstart']} to {inp['tstop']} UTC",
        "roughness": f"uniform Manning {inp['manning']} s m-1/3",
        "boundary": boundary_text(case),
        "meteo": (
            "ERA5 wind and pressure (master /meteo), 10 km RD grid, baro on, default wind drag"
            if "netamuamvfile" in inp
            else "none"
        ),
        "discharge": (
            "Scheldt at Schelle (master /discharge, daily, computed) as a point source"
            if "srcfile" in inp
            else "none"
        ),
        "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--write", metavar="RUN_ID")
    parser.add_argument("--spinup-days", type=float, default=1.0, help="excluded from the check")
    args = parser.parse_args()
    ds = run(args.case, args.out)
    after = pd.Timestamp(ds["time"].values[0]) + pd.Timedelta(days=args.spinup_days)
    print(f"eWaterCycle run: {ds.sizes['time']} samples in {ds.attrs['wall_clock_s']} s")
    print(f"container stopped after finalize: {container_stopped()}")
    diff = max_diff_to_his(ds, args.out, after)
    print(f"max |eWaterCycle - sfincs_his.nc| = {diff:.2e} m (tolerance {TOLERANCE_M} m)")
    if diff > TOLERANCE_M:
        raise RuntimeError(f"Stage C check failed: {diff:.3f} m > {TOLERANCE_M} m")
    ds.to_netcdf(args.out / "stations.nc")
    if args.write:
        prov = provenance(args.case)
        print(f"wrote {write_run(args.write, ds, prov)} (master {open_master().attrs['version']})")


if __name__ == "__main__":
    main()
