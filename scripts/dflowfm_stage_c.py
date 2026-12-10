"""Phase 4 Stage C: the eWaterCycle D-Flow FM plugin against the standalone model.

    python scripts/dflowfm_stage_c.py [--start 2019-03-01] [--days 8]

Four runs of the Stage A case (two at a time, 4 CPUs each):
1. standalone `dflowfm` with the .bc boundary;
2. eWaterCycle (`zeeland.plugin.dflowfm.DflowFM` via `zeeland.model.dflowfm_run`), .bc boundary:
   acceptance (spec): water level at every gauge equals run 1's his output to 1e-6 m, and no
   container is left after `finalize()`;
3. and 4. eWaterCycle with the REALTIME boundary set live through BMI from master /boundary,
   once and 5 times per 10-min exchange: their difference to run 1 at the gauges shows what
   live forcing costs (choice of `substeps` for Phase 5).
Writes reports/figures/phase4/stage_c.json.
"""

import argparse
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr

from zeeland.ingest.common import REPO_ROOT
from zeeland.model import dflowfm, dflowfm_run
from zeeland.model.bathymetry import load_config

OUT = REPO_ROOT / "reports" / "figures" / "phase4" / "stage_c.json"


def his_levels(case: Path, ds: xr.Dataset) -> np.ndarray:
    with xr.open_dataset(case / "output" / "zeeland_his.nc") as his:
        names = [n.decode().strip() if isinstance(n, bytes) else str(n).strip()
                 for n in his["station_name"].values]  # fmt: skip
        order = [names.index(s) for s in map(str, ds["station_id"].values)]
        sel = his["waterlevel"].sel(time=ds["time"].values)
        return sel.values[:, order].T


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--start", default="2019-03-01")
    p.add_argument("--days", type=float, default=8)
    p.add_argument("--out", type=Path, default=REPO_ROOT / "runs" / "dflowfm_stageC")
    a = p.parse_args()
    cfg = load_config()
    root = a.out.resolve()
    shutil.rmtree(root, ignore_errors=True)
    cases = {
        "standalone": dflowfm.write_case(root / "standalone", a.start, a.days, cfg).parent,
        "ewc_bc": dflowfm.write_case(root / "ewc_bc", a.start, a.days, cfg).parent,
        "ewc_rt1": dflowfm.write_case(root / "ewc_rt1", a.start, a.days, cfg, "realtime").parent,
        "ewc_rt5": dflowfm.write_case(root / "ewc_rt5", a.start, a.days, cfg, "realtime").parent,
    }

    def ewc(name: str, cpuset: str, substeps: int = 1) -> xr.Dataset:
        return dflowfm_run.run(cases[name], root / f"{name}_model", cpuset=cpuset,
                               substeps=substeps)  # fmt: skip

    with ThreadPoolExecutor(2) as pool:
        f_sa = pool.submit(dflowfm.run, cases["standalone"], 4, "0-3")
        f_bc = pool.submit(ewc, "ewc_bc", "4-7")
        f_sa.result()
        ds_bc = f_bc.result()
        stopped = dflowfm_run.container_stopped()
        f_rt1 = pool.submit(ewc, "ewc_rt1", "0-3", 1)
        f_rt5 = pool.submit(ewc, "ewc_rt5", "4-7", 5)
        ds_rt1, ds_rt5 = f_rt1.result(), f_rt5.result()

    ref = his_levels(cases["standalone"], ds_bc)
    diff_bc = float(np.max(np.abs(ds_bc["water_level"].values - ref)))
    own_his = dflowfm_run.max_diff_to_his(ds_bc, root / "ewc_bc_model")
    spin = ds_bc["time"].values >= np.datetime64(pd.Timestamp(a.start) + pd.Timedelta(days=1))
    live = {}
    for name, ds in (("substeps_1", ds_rt1), ("substeps_5", ds_rt5)):
        d = ds["water_level"].values[:, spin] - ref[:, spin]
        live[name] = {
            "max_abs_m": float(np.max(np.abs(d))),
            "rmse_m": float(np.sqrt(np.mean(d**2))),
            "rmse_per_gauge_m": dict(
                zip(
                    map(str, ds["station_id"].values),
                    np.round(np.sqrt(np.mean(d**2, axis=1)), 4).tolist(),
                    strict=True,
                )
            ),  # fmt: skip
            "wall_clock_s": ds.attrs["wall_clock_s"],
        }
    result = {
        "window": f"{a.start} + {a.days} days",
        "image": dflowfm.image(),
        "ewc_vs_standalone_max_abs_m": diff_bc,
        "ewc_vs_own_his_max_abs_m": own_his,
        "pass_1e-6": diff_bc <= 1e-6,
        "container_stopped_after_finalize": stopped,
        "ewc_bc_wall_clock_s": ds_bc.attrs["wall_clock_s"],
        "live_forcing_vs_bc_after_day_1": live,
    }
    OUT.write_text(json.dumps(result, indent=1) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
