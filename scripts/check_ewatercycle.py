"""Phase 3 check: run the LeakyBucket model through a full eWaterCycle BMI cycle.

The forcing is a synthetic, deterministic TEST FIXTURE (seasonal sine), not project data:
real lumped forcing needs ESMValTool + ERA5/CMIP access, which Phase 3 does not depend on.

Usage: python scripts/check_ewatercycle.py [--out runs/phase3_check]
Prints the SHA-256 of the discharge series; two runs must print the same hash.
"""

import argparse
import hashlib
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
from ewatercycle.base.forcing import GenericLumpedForcing
from ewatercycle.models import LeakyBucket

START, END = "2019-01-01T00:00:00Z", "2019-12-31T00:00:00Z"


def write_fixture_forcing(directory: Path) -> GenericLumpedForcing:
    directory.mkdir(parents=True, exist_ok=True)
    time = pd.date_range("2019-01-01", "2019-12-31", freq="D")
    doy = np.arange(time.size)
    pr = 2e-5 * (1 + np.sin(2 * np.pi * doy / 365.0))  # kg m-2 s-1
    tas = 283.15 + 8 * np.sin(2 * np.pi * (doy - 100) / 365.0)  # K
    for name, values, units in (("pr", pr, "kg m-2 s-1"), ("tas", tas, "K")):
        da = xr.DataArray(values, coords={"time": time}, dims="time", name=name)
        da.attrs["units"] = units
        da.to_netcdf(directory / f"{name}.nc")
    return GenericLumpedForcing(
        directory=directory,
        start_time=START,
        end_time=END,
        filenames={"pr": "pr.nc", "tas": "tas.nc"},
    )


def run(out: Path) -> np.ndarray:
    forcing = write_fixture_forcing(out / "forcing")
    model = LeakyBucket(forcing=forcing)
    cfg_file, _ = model.setup(leakiness=0.05, cfg_dir=str(out / "model"))
    model.initialize(cfg_file)
    discharge = []
    try:
        while model.time < model.end_time:
            model.update()
            discharge.append(model.get_value("discharge")[0])
    finally:
        model.finalize()
    return np.asarray(discharge)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=Path("runs/phase3_check"))
    args = parser.parse_args()
    q = run(args.out.resolve())
    np.save(args.out / "discharge.npy", q)
    print(f"steps={q.size} mean={q.mean():.6e} sha256={hashlib.sha256(q.tobytes()).hexdigest()}")


if __name__ == "__main__":
    main()
