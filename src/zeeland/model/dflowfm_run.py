"""Run a D-Flow FM case through eWaterCycle, sample the validation gauges, and check the result.

Usage: python -m zeeland.model.dflowfm_run --case runs/<case> --out runs/<run_id>/model
           [--substeps N] [--barrier-control] [--write <run_id>] [--spinup-days D]

Each 10-min exchange (spec section 3) with `zeeland.plugin.dflowfm.DflowFM`:
- REALTIME boundary (case written with `boundary="realtime"`): `zbndz` is set from the case's
  `sea_levels.nc` (16 master points) through the weights of `boundary_weights`, at the middle
  of each of `substeps` sub-intervals (Stage B: boundary cells follow `zbndz` in index order).
- Oosterscheldekering control (`barrier_control`, storm runs): all three openings close
  (`GateLowerEdgeLevel` = sill) when the observed Roompot Buiten level reaches the closure
  criterion (+3.0 m NAP, structures.yaml) within the next `CLOSE_LEAD` (perfect forecast);
  they reopen when the modelled outside level (Roompot Buiten) falls below the inside level
  (Stavenisse). Closures are listed in the result's attributes.
- Water level at the gauge cells with `get_value_at_indices("s1")`.

Check (spec Stage C): the eWaterCycle samples equal the model's own his output
(`output/zeeland_his.nc`) to 1e-6 m at all gauges and times.
"""

import argparse
import hashlib
import json
import subprocess
import time
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
import yaml
from ewatercycle.base.parameter_set import ParameterSet

from zeeland.ingest.common import REPO_ROOT, source_dir
from zeeland.master.io import open_master, validation_stations, write_run
from zeeland.model.dflowfm import MDU, SEA_LEVELS, boundary_weights
from zeeland.model.sfincs import BOUNDARY_FILE
from zeeland.plugin.dflowfm import BMI_IMAGE, DflowFM, _client, _container, read_mdu_value

DT_EXCHANGE = 600.0  # s
TOLERANCE_M = 1e-6  # spec Stage C
OPENINGS = ("hammen", "schaar", "roompot")
OUTSIDE, INSIDE = "oosterschelde.roompotsluis.buiten", "stavenisse"
CLOSE_LEAD = pd.Timedelta("3h")


class BoundaryFeed:
    """zbndz from the master boundary points, linear in time and along the boundary line."""

    def __init__(self, case: Path, ghost_xy: np.ndarray):
        levels = xr.open_dataset(case / SEA_LEVELS)["water_level"].load()
        ref = reference_time(case)
        self.t = (pd.DatetimeIndex(levels["time"].values) - ref).total_seconds().to_numpy()
        self.v = levels.transpose("time", "bnd_point").values
        line = np.loadtxt(case / "sea.pli", skiprows=2)
        self.a, self.b, self.w = boundary_weights(ghost_xy[:, 0], ghost_xy[:, 1], line)

    def __call__(self, t: float) -> np.ndarray:
        if t < self.t[0] or t > self.t[-1]:
            raise ValueError(f"boundary levels do not cover t = {t} s")
        v = np.array([np.interp(t, self.t, self.v[:, i]) for i in range(self.v.shape[1])])
        return self.w * v[self.a] + (1 - self.w) * v[self.b]


class BarrierControl:
    """Close the Oosterscheldekering on a perfect forecast of the closure criterion."""

    def __init__(self, ref: pd.Timestamp, sill: float, open_levels: dict[str, float],
                 obs: pd.Series | None = None, criterion: float | None = None):  # fmt: skip
        if criterion is None:
            v = yaml.safe_load((source_dir("structures") / "structures.yaml").read_text())
            criterion = v["oosterscheldekering"]["closure_level_roompot_buiten"]["value"]
        if obs is None:  # observed water level at Roompot Buiten
            st = validation_stations()
            i = list(map(str, st["station_id"].values)).index(OUTSIDE)
            obs = st["water_level"].isel(station=i).to_series()
        self.criterion, self.obs = criterion, obs
        self.ref, self.sill, self.open_levels = ref, sill, open_levels
        self.closed, self.events = False, []

    def step(self, model, t: float, outside: float, inside: float) -> None:
        now = self.ref + pd.Timedelta(seconds=t)
        if not self.closed:
            ahead = self.obs[now : now + CLOSE_LEAD]
            if len(ahead) and ahead.max() >= self.criterion:
                self._set(model, {o: self.sill for o in OPENINGS})
                self.closed = True
                self.events.append({"closed": str(now)})
        elif outside < inside:
            self._set(model, self.open_levels)
            self.closed = False
            self.events[-1]["opened"] = str(now)

    @staticmethod
    def _set(model, levels: dict[str, float]) -> None:
        for o, z in levels.items():
            model.set_raw(f"generalstructures/osk_{o}/GateLowerEdgeLevel", z)


def reference_time(case: Path) -> pd.Timestamp:
    return pd.to_datetime(read_mdu_value((case / MDU).read_text(), "refDate"), format="%Y%m%d")


def run(case: Path, out: Path, cpuset: str | None = None, substeps: int = 1,
        barrier_control: bool = False) -> xr.Dataset:  # fmt: skip
    """Run `case` through eWaterCycle; water level at the validation gauges every 10 min."""
    ps = ParameterSet(name=case.name, directory=case.resolve(), config=MDU,
                      target_model="dflowfm")  # fmt: skip
    model = DflowFM(parameter_set=ps, cpuset=cpuset)
    cfg_file, cfg_dir = model.setup(cfg_dir=str(out.resolve()))
    try:
        model.initialize(cfg_file)
    except Exception:  # finalize() will not run: remove the container here
        with suppress(Exception):
            _container(model._bmi).remove(force=True)
        raise
    bmi = _client(model._bmi)
    ref = reference_time(case)
    st = validation_stations()
    rows = [r.split() for r in (case / "zeeland_obs.xyn").read_text().splitlines() if r.strip()]
    names = [r[2] for r in rows]
    obs_xy = np.array([[float(r[0]), float(r[1])] for r in rows])
    idx = model.cell_indices(obs_xy[:, 0], obs_xy[:, 1]).astype(np.int64)
    feed = None
    if (case / SEA_LEVELS).exists():
        bnd = model.boundary_slice()
        feed = BoundaryFeed(case, np.c_[model.get_raw("xz")[bnd], model.get_raw("yz")[bnd]])
    control = None
    if barrier_control:
        sill = float(model.get_raw("generalstructures/osk_roompot/CrestLevel")[0])
        open_levels = {o: float(model.get_raw(f"generalstructures/osk_{o}/GateLowerEdgeLevel")[0])
                       for o in OPENINGS}  # fmt: skip
        control = BarrierControl(ref, sill, open_levels)
    marks, levels = [], []
    start = time.time()
    try:
        t = model.time
        while t < model.end_time - 1e-6:
            target = (np.floor(t / DT_EXCHANGE + 1e-9) + 1) * DT_EXCHANGE
            if feed is not None:
                edges = np.linspace(t, target, substeps + 1)
                for a, b in zip(edges[:-1], edges[1:], strict=True):
                    bmi.set_value("zbndz", feed((a + b) / 2))
                    bmi.update_until(float(b))
            else:
                bmi.update_until(float(target))
            t = model.time
            s1 = bmi.get_value_at_indices("s1", np.empty(len(idx)), idx)
            marks.append(t)
            levels.append(s1)
            if control is not None:
                control.step(model, t, s1[names.index(OUTSIDE)], s1[names.index(INSIDE)])
    finally:
        model.finalize()
    elapsed = time.time() - start
    order = [names.index(s) for s in map(str, st["station_id"].values)]
    values = np.array(levels)[:, order].T
    ds = xr.Dataset(
        {
            "water_level": (
                ("station", "time"),
                values,
                {
                    "standard_name": "sea_surface_height_above_geopotential_datum",
                    "long_name": "D-Flow FM water level in the cell nearest the station",
                    "units": "m",
                    "datum": "NAP",
                },
            ),
        },
        coords={
            "time": ref + pd.to_timedelta(marks, unit="s"),
            "station_id": ("station", st["station_id"].values),
            "x_rd": ("station", st["x_rd"].values),
            "y_rd": ("station", st["y_rd"].values),
            "x_model": ("station", obs_xy[order, 0]),
            "y_model": ("station", obs_xy[order, 1]),
            "cell_index": ("station", idx[order]),
        },
    )
    ds.attrs["wall_clock_s"] = round(elapsed, 1)
    ds.attrs["boundary_substeps"] = substeps if feed is not None else 0
    if control is not None:
        ds.attrs["barrier_closures"] = json.dumps(control.events)
    return ds


def max_diff_to_his(ds: xr.Dataset, run_dir: Path) -> float:
    """Largest |eWaterCycle sample - D-Flow FM his output| over common times and gauges."""
    with xr.open_dataset(run_dir / "output" / "zeeland_his.nc") as his:
        names = [n.decode().strip() if isinstance(n, bytes) else str(n).strip()
                 for n in his["station_name"].values]  # fmt: skip
        order = [names.index(s) for s in map(str, ds["station_id"].values)]
        wl = his["waterlevel"].load().values[:, order].T
        times = his["time"].values
    common, i_ewc, i_his = np.intersect1d(ds["time"].values, times, True, True)
    if common.size == 0:
        raise ValueError("no common output times with zeeland_his.nc")
    return float(np.abs(ds["water_level"].values[:, i_ewc] - wl[:, i_his]).max())


def container_stopped(image: str = BMI_IMAGE) -> bool:
    out = subprocess.run(["docker", "ps", "-q", "--filter", f"ancestor={image}"],
                         capture_output=True, text=True)  # fmt: skip
    return out.stdout.strip() == ""


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def provenance(case: Path, ds: xr.Dataset | None = None) -> dict:
    text = (case / MDU).read_text()
    ref = reference_time(case)
    t0 = ref + pd.Timedelta(seconds=float(read_mdu_value(text, "tStart")))
    t1 = ref + pd.Timedelta(seconds=float(read_mdu_value(text, "tStop")))
    out = subprocess.run(["docker", "image", "inspect", BMI_IMAGE],
                         capture_output=True, text=True, check=True).stdout  # fmt: skip
    inspect = json.loads(out)[0]
    labels = inspect["Config"]["Labels"]
    git = subprocess.run(["git", "-C", str(REPO_ROOT), "describe", "--always", "--dirty"],
                         capture_output=True, text=True, check=True).stdout.strip()  # fmt: skip
    ext = (case / "zeeland_bnd.ext").read_text()
    files = sorted(p.name for p in case.iterdir() if p.is_file())
    prov = {
        "model": f"D-Flow FM (Deltares/Delft3D {labels.get('nl.deltares.delft3d.tag', '?')}, "
        f"commit {labels.get('org.opencontainers.image.revision', '?')})",
        "model_image": (inspect["RepoDigests"] or [inspect["Id"]])[0],
        "plugin": "zeeland.plugin.dflowfm.DflowFM",
        "git_commit": git,
        "input_sha256": json.dumps({f: sha256(case / f) for f in files}),
        "forcing_window": f"{t0:%Y%m%d %H%M%S} to {t1:%Y%m%d %H%M%S} UTC",
        "roughness": f"uniform Manning {read_mdu_value(text, 'unifFrictCoef')} s m-1/3",
        "boundary": (case / BOUNDARY_FILE).read_text().strip(),
        "meteo": (
            "ERA5 wind and pressure (master /meteo), 10 km RD grid, D-Flow FM default wind drag"
            if "[Meteo]" in ext
            else "none"
        ),
        "discharge": "Scheldt at Schelle (master /discharge, daily, computed) as a lateral at Doel",
        "barrier": "Oosterscheldekering: OSM gates as general structures"
        + (
            " with closure control"
            if ds is not None and "barrier_closures" in ds.attrs
            else ", open"
        )  # fmt: skip
        + ("" if "barrier_structures" in read_mdu_value(text, "structureFile") else " (absent)"),
        "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    if ds is not None and "barrier_closures" in ds.attrs:
        prov["barrier_closures"] = ds.attrs["barrier_closures"]
    return prov


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawTextHelpFormatter)  # fmt: skip
    parser.add_argument("--case", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--substeps", type=int, default=1)
    parser.add_argument("--barrier-control", action="store_true")
    parser.add_argument("--write", metavar="RUN_ID")
    args = parser.parse_args()
    ds = run(args.case, args.out, substeps=args.substeps, barrier_control=args.barrier_control)
    print(f"eWaterCycle run: {ds.sizes['time']} samples in {ds.attrs['wall_clock_s']} s")
    print(f"container stopped after finalize: {container_stopped()}")
    diff = max_diff_to_his(ds, args.out)
    print(f"max |eWaterCycle - zeeland_his.nc| = {diff:.2e} m (tolerance {TOLERANCE_M} m)")
    if diff > TOLERANCE_M:
        raise RuntimeError(f"Stage C check failed: {diff:.2e} m > {TOLERANCE_M} m")
    ds.to_netcdf(args.out / "stations.nc")
    if args.write:
        prov = provenance(args.case, ds)
        print(f"wrote {write_run(args.write, ds, prov)} (master {open_master().attrs['version']})")


if __name__ == "__main__":
    main()
