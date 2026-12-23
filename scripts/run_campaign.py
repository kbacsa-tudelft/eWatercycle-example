"""Run a campaign of model runs through eWaterCycle, in parallel, and store them in the master.

Usage: python scripts/run_campaign.py campaigns/<name>.yaml [--no-write] [--cpus-per-run N]
           [--start-number N]
       python scripts/run_campaign.py --store runs/<name>.json   (store runs made elsewhere)

Campaign file:
    name: calibration_2019
    cpus_per_run: 4             # each run's container is pinned to its own block of CPUs
    defaults: {start: "2019-02-26", end: "2019-05-01", spinup_days: 3, boundary: tide}
    # optional per run or in defaults: meteo: true, discharge: true, event: <name>
    # model: dflowfm (default sfincs). D-Flow FM runs get the sea boundary live through BMI
    # (REALTIME, `boundary` = tide / tide_surge / total), always the Scheldt lateral, and take
    # parameters {manning}, map_interval (s, 0 = no map), substeps (boundary updates per
    # exchange) and barrier_control: true (Oosterscheldekering closures, storm runs).
    runs:
      - {label: n0.020, parameters: {manning: 0.020}}
      - {label: n0.024, parameters: {manning: 0.024}}

Every run gets the next free run id (run_YYYYMMDD_NNN, today's date) and a directory
runs/<run_id>/ with case/, model/, stations.nc, skill.json, provenance.json, run.log and a
status file (queued, running, done, failed, stored). Runs go in parallel (CPU count //
cpus_per_run at a time); only this parent process writes to the master, one run at a time,
checking that the /stations checksum is unchanged. A summary goes to runs/<campaign name>.json.
After runs are stored, the dashboard (reports/dashboard/) is rebuilt (spec section 9).
"""

import argparse
import copy
import json
import logging
import os
import re
import socket
import traceback
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import UTC, datetime
from multiprocessing import Manager
from pathlib import Path

import pandas as pd
import xarray as xr
import yaml

from zeeland.analysis.harmonics import constituent_errors
from zeeland.analysis.validation import compare
from zeeland.ingest.common import REPO_ROOT
from zeeland.master.io import group_checksum, open_master, validation_stations, write_run
from zeeland.model import dflowfm, dflowfm_run
from zeeland.model.bathymetry import load_config
from zeeland.model.sfincs import write_case
from zeeland.model.sfincs_run import TOLERANCE_M, max_diff_to_his, provenance, run

RUNS = REPO_ROOT / "runs"
SPRING_NEAP = pd.Timedelta(days=14.77)


def next_run_ids(n: int, today: str | None = None, first: int = 1) -> list[str]:
    """The next n unused run ids for today, looking at the master /runs and at runs/, numbered
    from `first` on (--start-number: a separate range for a second machine on the same day)."""
    today = today or datetime.now(UTC).strftime("%Y%m%d")
    used = set(open_master()["runs"].children) | {p.name for p in RUNS.glob("run_*")}
    numbers = [int(m.group(1)) for u in used if (m := re.match(rf"run_{today}_(\d{{3}})$", u))]
    start = max([k for k in numbers if k >= first], default=first - 1) + 1
    return [f"run_{today}_{i:03d}" for i in range(start, start + n)]


def set_status(run_dir: Path, status: str) -> None:
    (run_dir / "status").write_text(status + "\n")


def skill(ds: xr.Dataset, spinup_days: float) -> dict:
    """Water level statistics and M2/S2/M4 errors per station after the spin-up."""
    t0 = pd.Timestamp(ds["time"].values[0]) + pd.Timedelta(days=spinup_days)
    obs = validation_stations()
    out = {}
    for i, name in enumerate(ds["station_id"].values):
        m = ds["water_level"].isel(station=i).to_series()
        m = m[m.index >= t0]
        o = obs["water_level"].isel(station=list(obs["station_id"].values).index(name))
        o = o.sel(time=slice(m.index[0], m.index[-1])).to_series()
        out[str(name)] = compare(m, o)
        if m.index[-1] - m.index[0] >= SPRING_NEAP:  # constituents need a spring-neap cycle
            out[str(name)] |= constituent_errors(m, o)
    return out


def run_dflowfm(spec: dict, run_dir: Path, cpuset: str, cfg: dict, log) -> tuple:
    """Write and run a D-Flow FM case; returns the samples, the his check and provenance."""
    days = (pd.Timestamp(spec["end"]) - pd.Timestamp(spec["start"])) / pd.Timedelta(days=1)
    dflowfm.write_case(
        run_dir / "case",
        spec["start"],
        days,
        cfg,
        boundary="realtime",
        levels=spec.get("boundary", "tide"),
        tide_model=spec.get("tide_model"),  # None: config default
        meteo=bool(spec.get("meteo")),
        manning=spec.get("parameters", {}).get("manning"),
        map_interval=spec.get("map_interval"),
    )
    ds = dflowfm_run.run(run_dir / "case", run_dir / "model", cpuset=cpuset,
                         substeps=spec.get("substeps", 1),
                         barrier_control=bool(spec.get("barrier_control")))  # fmt: skip
    diff = dflowfm_run.max_diff_to_his(ds, run_dir / "model")  # all times: spec Stage C
    if diff > dflowfm_run.TOLERANCE_M:
        raise RuntimeError(f"eWaterCycle vs zeeland_his.nc {diff:.2e} m > 1e-6 m")
    log.info("his check %.1e m", diff)
    return ds, diff, dflowfm_run.provenance(run_dir / "case", ds)


def run_one(spec: dict, run_dir: Path, slots) -> dict:
    """Worker: write the case, run it through eWaterCycle on a free CPU slot, compute skill."""
    log = logging.getLogger(spec["run_id"])
    handler = logging.FileHandler(run_dir / "run.log")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    cpuset = slots.get()
    try:
        set_status(run_dir, "running")
        cfg = load_config()
        if spec.get("model") == "dflowfm":
            log.info("spec %s, cpus %s", json.dumps(spec), cpuset)
            ds, diff, prov = run_dflowfm(spec, run_dir, cpuset, cfg, log)
            return finish(spec, run_dir, ds, diff, prov, cpuset, log)
        sfincs_cfg = copy.deepcopy(cfg["sfincs"])
        for key in ("boundary", "tide_model", "meteo", "discharge"):  # override the config
            if key in spec:
                sfincs_cfg[key] = spec[key]
        sfincs_cfg["parameters"].update(spec.get("parameters", {}))
        log.info("spec %s, cpus %s", json.dumps(spec), cpuset)
        write_case(run_dir / "case", spec["start"], spec["end"], sfincs_cfg, cfg["crs"])
        ds = run(run_dir / "case", run_dir / "model", cpuset=cpuset)
        spinup_end = pd.Timestamp(spec["start"]) + pd.Timedelta(days=spec["spinup_days"])
        diff = max_diff_to_his(ds, run_dir / "model", spinup_end)  # after the spin-up
        if diff > TOLERANCE_M:
            raise RuntimeError(f"eWaterCycle vs sfincs_his.nc {diff:.3f} m > {TOLERANCE_M} m")
        return finish(spec, run_dir, ds, diff, provenance(run_dir / "case"), cpuset, log)
    except Exception:
        log.error(traceback.format_exc())
        set_status(run_dir, "failed")
        return {"run_id": spec["run_id"], "ok": False}
    finally:
        slots.put(cpuset)


def finish(spec: dict, run_dir: Path, ds: xr.Dataset, diff: float, prov: dict, cpuset: str,
           log) -> dict:  # fmt: skip
    """Save samples, provenance and skill of a finished run."""
    ds.attrs["his_check_max_diff_m"] = float(f"{diff:.3g}")
    ds.to_netcdf(run_dir / "stations.nc")
    prov |= {
        "campaign": spec["campaign"],
        "label": spec.get("label", ""),
        "event": spec.get("event", ""),
        "spinup_days": spec["spinup_days"],
        "his_check_max_diff_m": float(f"{diff:.3g}"),
        "host": socket.gethostname(),
        "cpuset": cpuset,
    }
    (run_dir / "provenance.json").write_text(json.dumps(prov, indent=1) + "\n")
    result = skill(ds, spec["spinup_days"])
    (run_dir / "skill.json").write_text(json.dumps(result, indent=1) + "\n")
    log.info("done in %s s, his check %.2g m", ds.attrs["wall_clock_s"], diff)
    set_status(run_dir, "done")
    return {"run_id": spec["run_id"], "ok": True}


def store(run_id: str, runs_dir: Path = RUNS) -> str:
    """Parent only: write one finished run (possibly from another machine) to the master,
    with the provenance recorded where it ran, guarding /stations."""
    run_dir = runs_dir / run_id
    before = group_checksum("stations")
    ds = xr.open_dataset(run_dir / "stations.nc").load()
    prov = json.loads((run_dir / "provenance.json").read_text())
    prov["stations_sha256"] = before
    group = write_run(run_id, ds, prov)
    if group_checksum("stations") != before:
        raise RuntimeError(f"/stations changed while writing {run_id}")
    set_status(run_dir, "stored")
    return group


def rebuild_dashboard() -> None:
    """Spec section 9: the dashboard follows the master after runs are stored. A failure here
    is logged, not raised: the runs are already stored."""
    from zeeland.analysis.dashboard import build

    try:
        logging.info("dashboard: %s", build())
    except Exception:
        logging.warning("dashboard rebuild failed:\n%s", traceback.format_exc())


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path, nargs="?")
    parser.add_argument("--no-write", action="store_true", help="do not store runs in the master")
    parser.add_argument("--cpus-per-run", type=int)
    parser.add_argument(
        "--start-number", type=int, default=1, metavar="N", help="number run ids from N on "
        "(e.g. 101 on the PC while the VM runs a campaign the same day; default 1)",
    )  # fmt: skip
    parser.add_argument(
        "--store", type=Path, metavar="SUMMARY", help="store the finished, not yet stored runs "
        "of a campaign summary (runs/<name>.json), e.g. after copying them from the VM",
    )  # fmt: skip
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", force=True)
    if args.store:
        runs_dir = args.store.parent  # run folders sit next to the summary, here or copied
        stored = 0
        for r in json.loads(args.store.read_text())["runs"]:
            status = (runs_dir / r["run_id"] / "status").read_text().strip()
            if r["ok"] and status == "done":
                group = store(r["run_id"], runs_dir)
                logging.info("%s %s: %s", r["run_id"], r.get("label", ""), group)
                stored += 1
        if stored:
            rebuild_dashboard()
        return
    camp = yaml.safe_load(args.campaign.read_text())
    cfg = load_config()
    defaults = {"spinup_days": cfg["sfincs"]["spinup_days"], "boundary": "tide"}
    defaults |= camp.get("defaults", {})
    # Run entries override defaults; `parameters` (sfincs.inp keywords) merge key by key.
    specs = [
        defaults | r | {"parameters": defaults.get("parameters", {}) | r.get("parameters", {})}
        for r in camp["runs"]
    ]
    for spec, run_id in zip(specs, next_run_ids(len(specs), first=args.start_number), strict=True):
        spec["run_id"], spec["campaign"] = run_id, camp["name"]

    per_run = args.cpus_per_run or camp.get("cpus_per_run", 4)
    n_slots = max(1, (os.cpu_count() or 1) // per_run)
    manager = Manager()
    slots = manager.Queue()
    for k in range(n_slots):
        slots.put(f"{k * per_run}-{(k + 1) * per_run - 1}")
    logging.info("%s: %d runs, %d at a time on %d CPUs each", camp["name"], len(specs), n_slots,
                 per_run)  # fmt: skip

    summary = {"campaign": camp["name"], "started": datetime.now(UTC).isoformat(), "runs": []}
    with ProcessPoolExecutor(max_workers=n_slots) as pool:
        futures = {}
        for spec in specs:
            run_dir = RUNS / spec["run_id"]
            run_dir.mkdir(parents=True)
            set_status(run_dir, "queued")
            futures[pool.submit(run_one, spec, run_dir, slots)] = spec
        for fut in as_completed(futures):
            spec, result = futures[fut], fut.result()
            entry = {**spec, "ok": result["ok"]}
            if result["ok"] and not args.no_write:
                entry["group"] = store(spec["run_id"])
            logging.info("%s %s: %s", spec["run_id"], spec.get("label", ""),
                         entry.get("group", "ok" if result["ok"] else "FAILED"))  # fmt: skip
            summary["runs"].append(entry)
    summary["finished"] = datetime.now(UTC).isoformat()
    (RUNS / f"{camp['name']}.json").write_text(json.dumps(summary, indent=1) + "\n")
    if any("group" in r for r in summary["runs"]):
        rebuild_dashboard()
    if not all(r["ok"] for r in summary["runs"]):
        raise SystemExit("some runs failed; see runs/<run_id>/run.log")


if __name__ == "__main__":
    main()
