"""Phase 4 Stage B: BMI tests of the D-Flow FM image on the Zeeland Stage A case.

    python scripts/dflowfm_stage_b.py [--start 2019-03-01] [--out runs/dflowfm_stageB]

All runs use the pinned image (environment/dflowfm.image) through grpc4bmi, exchange every
10 min, and last 30 h: 1 day of spin-up, then 6 h of test from `T_TEST`.

- T0 (case `bc`): `s1` read through BMI at the 9 gauge cells equals the standalone run's
  his output (same case, standalone `dflowfm`) to 1e-6 m over the spin-up day.
- T1 (case `bc`): `zbndz` set to 1.0 m before every exchange for 6 h, with the .bc series
  present.
- T2 (case `constant`): the same, with a placeholder .bc series of 0 m.
- T3 (case `realtime`, `forcingFile = REALTIME`): spin-up driven live from master `/boundary`
  through `boundary_weights` (value at the middle of each 10-min interval), then 1.0 m for 6 h.
  Writes model/dflowfm/boundary_map.json.
- Order (case `realtime`, short session): `zbndz` set to a ramp 0.5-1.5 m by index for 1 h;
  the boundary cells (flow nodes `ndxi` to `ndx`) must equal it in index order.
- T4 (case `gate`, .bc boundary): from `T_TEST` the Roompot is closed through BMI
  (`generalstructures/osk_roompot/GateLowerEdgeLevel` = sill level); its discharge (his
  `general_structure_discharge`) is compared with the standalone run. (`gates/<id>/...` does
  not reach a `gate`: D-Flow FM converts it to a general structure, so the barrier is written
  as general structures.)

Pass for T1-T3: mean |s1 - 1.0| over the cells next to the boundary < 0.05 m in the last 2 h of
the override. T4: mean |Q| through the Roompot drops by more than 90%.
Writes reports/figures/phase4/stage_b.json and stage_b.png.
"""

import argparse
import json
import shutil
from contextlib import contextmanager
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import xarray as xr  # noqa: E402

from zeeland.ingest.common import REPO_ROOT  # noqa: E402
from zeeland.master.io import forcing_window  # noqa: E402
from zeeland.model import dflowfm  # noqa: E402
from zeeland.model.bathymetry import load_config  # noqa: E402
from zeeland.model.sfincs import boundary_series  # noqa: E402

DT = 600.0
DAYS = 1.25
T_TEST = 86400.0  # s after start: override / gate closure starts
T_END = DAYS * 86400.0
OVERRIDE = 1.0  # m NAP
GATE = "osk_roompot"
OUT_FIG = REPO_ROOT / "reports" / "figures" / "phase4"
MAP_FILE = REPO_ROOT / "model" / "dflowfm" / "boundary_map.json"


@contextmanager
def session(case: Path):
    from grpc4bmi.bmi_client_docker import BmiClientDocker

    m = BmiClientDocker(dflowfm.image(), work_dir=str(case), delay=5, timeout=900)
    try:
        m.initialize(str(case / dflowfm.MDU))
        yield m
        m.finalize()
    finally:
        container = m.container
        del m.container  # so grpc4bmi's __del__ does not try to stop it again
        del m
        try:
            container.stop()
            container.remove()
        except Exception:
            pass


def get(m, name: str) -> np.ndarray:
    n = m.get_var_nbytes(name) // m.get_var_itemsize(name)
    return m.get_value(name, np.empty(n, dtype=m.get_var_type(name)))


def obs_xy(case: Path) -> tuple[list[str], np.ndarray]:
    rows = [r.split() for r in (case / "zeeland_obs.xyn").read_text().splitlines() if r.strip()]
    return [r[2] for r in rows], np.array([[float(r[0]), float(r[1])] for r in rows])


def nearest(cx: np.ndarray, cy: np.ndarray, pts: np.ndarray) -> np.ndarray:
    return np.array([int(np.argmin((cx - x) ** 2 + (cy - y) ** 2)) for x, y in pts])


def run(case: Path, zbndz_fn=None, override: bool = False, gate_level: float | None = None) -> dict:
    """One BMI run; returns series sampled every 10 min.

    zbndz_fn(t): zbndz values to set before the exchange starting at t (REALTIME boundary);
    override: set zbndz to OVERRIDE from T_TEST; gate_level: close the gate from T_TEST."""
    out = {"t": [], "obs": [], "near": [], "ghost": [], "zset": []}
    with session(case) as m:
        ndxi, ndx = int(get(m, "ndxi")[0]), int(get(m, "ndx")[0])
        xz, yz = get(m, "xz"), get(m, "yz")
        names, oxy = obs_xy(case)
        obs_cells = nearest(xz[:ndxi], yz[:ndxi], oxy)
        ghost = np.arange(ndxi, ndx)
        near_cells = np.unique(nearest(xz[:ndxi], yz[:ndxi], np.c_[xz[ghost], yz[ghost]]))
        out.update(names=names, ndxi=ndxi, ndx=ndx, ghost_xy=np.c_[xz[ghost], yz[ghost]])
        t = m.get_current_time()
        while t < T_END - 1e-6:
            zset = None
            if override and t >= T_TEST:
                zset = np.full(ndx - ndxi, OVERRIDE)
            elif zbndz_fn is not None:
                zset = zbndz_fn(t)
            if zset is not None:
                m.set_value("zbndz", zset.astype(float))
            if gate_level is not None and t >= T_TEST:
                m.set_value(f"generalstructures/{GATE}/GateLowerEdgeLevel", np.array([gate_level]))
            m.update_until(t + DT)
            t = m.get_current_time()
            s1 = get(m, "s1")
            out["t"].append(t)
            out["obs"].append(s1[obs_cells])
            out["near"].append(s1[near_cells].mean())
            out["ghost"].append(s1[ghost])
            out["zset"].append(np.full(len(ghost), np.nan) if zset is None else zset)
    return {k: (np.array(v) if isinstance(v, list) and k != "names" else v) for k, v in out.items()}


def his(case: Path) -> xr.Dataset:
    return xr.open_dataset(case / "output" / "zeeland_his.nc").load()


def his_seconds(ds: xr.Dataset, ref: pd.Timestamp) -> np.ndarray:
    return (pd.DatetimeIndex(ds["time"].values) - ref).total_seconds().to_numpy()


def gate_q(ds: xr.Dataset) -> np.ndarray:
    ids = [i.decode().strip() if isinstance(i, bytes) else str(i).strip()
           for i in ds["general_structure_name"].values]  # fmt: skip
    return ds["general_structure_discharge"].values[:, ids.index(GATE)]


def order_check(case: Path) -> dict:
    """Set zbndz to a ramp by index for 1 h; the boundary cells must follow it in order."""
    with session(case) as m:
        ndxi, ndx = int(get(m, "ndxi")[0]), int(get(m, "ndx")[0])
        ramp = 0.5 + np.arange(ndx - ndxi) / (ndx - ndxi)
        for k in range(6):
            m.set_value("zbndz", ramp)
            m.update_until(DT * (k + 1))
        ghost = get(m, "s1")[ndxi:ndx]
    return {
        "max_abs_diff_m": float(np.max(np.abs(ghost - ramp))),
        "corr": float(np.corrcoef(ghost, ramp)[0, 1]),
        "corr_reversed": float(np.corrcoef(ghost, ramp[::-1])[0, 1]),
    }


def override_metric(r: dict) -> float:
    last = (r["t"] > T_TEST + 4 * 3600) & (r["t"] <= T_TEST + 6 * 3600 + 1)
    return float(np.mean(np.abs(r["near"][last] - OVERRIDE)))


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--start", default="2019-03-01")
    p.add_argument("--out", type=Path, default=REPO_ROOT / "runs" / "dflowfm_stageB")
    a = p.parse_args()
    cfg = load_config()
    ref = pd.Timestamp(a.start)
    root = a.out.resolve()
    if root.exists():
        shutil.rmtree(root)
    cases = {}
    for name, kind in [("standalone", "bc"), ("bc", "bc"), ("constant", "constant"),
                       ("realtime", "realtime"), ("gate", "bc")]:  # fmt: skip
        cases[name] = root / name
        dflowfm.write_case(cases[name], a.start, DAYS, cfg, kind)

    # Live forcing for the realtime case: master boundary points -> zbndz through the weights
    pli = np.loadtxt(cases["realtime"] / "sea.pli", skiprows=2)
    end = ref + pd.Timedelta(days=DAYS) + pd.Timedelta("1h")
    _, wl = boundary_series(forcing_window(str(ref), str(end))["boundary"].to_dataset(), cfg["crs"])
    wl_t = (pd.DatetimeIndex(wl["time"].values) - ref).total_seconds().to_numpy()
    state = {}

    def live(t: float) -> np.ndarray:  # value at the middle of the coming interval
        if "w" not in state:
            gx, gy = state["ghost_xy"].T
            ia, ib, wa = dflowfm.boundary_weights(gx, gy, pli)
            state.update(w=(ia, ib, wa))
        ia, ib, wa = state["w"]
        tm = t + DT / 2
        v = np.array([np.interp(tm, wl_t, wl.values[:, i]) for i in range(wl.shape[1])])
        return wa * v[ia] + (1 - wa) * v[ib]

    # ghost positions are needed before the first update: read them in a short session
    with session(cases["realtime"]) as m:
        ndxi, ndx = int(get(m, "ndxi")[0]), int(get(m, "ndx")[0])
        state["ghost_xy"] = np.c_[get(m, "xz")[ndxi:ndx], get(m, "yz")[ndxi:ndx]]
    shutil.rmtree(cases["realtime"] / "output", ignore_errors=True)
    print("order check ...", flush=True)
    order_result = order_check(cases["realtime"])
    shutil.rmtree(cases["realtime"] / "output", ignore_errors=True)

    print("standalone run ...", flush=True)
    dflowfm.run(cases["standalone"], threads=4)
    print("T0/T1 (.bc) ...", flush=True)
    r_bc = run(cases["bc"], override=True)
    print("T2 (constant) ...", flush=True)
    r_const = run(cases["constant"], override=True)
    print("T3 (realtime) ...", flush=True)
    r_rt = run(cases["realtime"], zbndz_fn=live, override=True)
    print("T4 (gate) ...", flush=True)
    run(cases["gate"], gate_level=-7.17)  # lower edge on the sill: closed

    # T0: BMI vs standalone his before the override
    h = his(cases["standalone"])
    hs = his_seconds(h, ref)
    names = [n.decode().strip() if isinstance(n, bytes) else str(n).strip()
             for n in h["station_name"].values]  # fmt: skip
    order = [names.index(n) for n in r_bc["names"]]
    before = r_bc["t"] <= T_TEST
    expected = np.array([h["waterlevel"].values[np.argmin(np.abs(hs - t)), order]
                         for t in r_bc["t"][before]])  # fmt: skip
    t0_diff = float(np.max(np.abs(r_bc["obs"][before] - expected)))

    # T3 live forcing vs .bc run at the gauges, spin-up day after 6 h
    settle = (r_rt["t"] >= 6 * 3600) & (r_rt["t"] <= T_TEST)
    live_vs_bc = float(np.max(np.abs(r_rt["obs"][settle] - r_bc["obs"][settle])))
    live_rmse = float(np.sqrt(np.mean((r_rt["obs"][settle] - r_bc["obs"][settle]) ** 2)))

    # T4: Roompot discharge with the gate closed vs open (standalone run, no override)
    q_open, q_closed = gate_q(h), gate_q(his(cases["gate"]))
    hb = hs
    win = (hb > T_TEST + 1800) & (hb <= T_TEST + 6 * 3600)
    q_ratio = float(np.mean(np.abs(q_closed[win])) / np.mean(np.abs(q_open[win])))

    result = {
        "window": f"{a.start} + {DAYS} days, test from +{T_TEST / 3600:.0f} h for 6 h",
        "image": dflowfm.image(),
        "T0_bmi_vs_standalone_max_abs_m": t0_diff,
        "T0_pass": t0_diff <= 1e-6,
        "T1_bc_present_mean_abs_dev_m": override_metric(r_bc),
        "T2_constant_series_mean_abs_dev_m": override_metric(r_const),
        "T3_realtime_mean_abs_dev_m": override_metric(r_rt),
        "override_pass": {
            k: override_metric(r) < 0.05 for k, r in (("T1", r_bc), ("T2", r_const), ("T3", r_rt))
        },  # fmt: skip
        "order_check": order_result,
        "order_pass": order_result["max_abs_diff_m"] < 1e-9,
        "T3_live_vs_bc_gauges_max_abs_m": live_vs_bc,
        "T3_live_vs_bc_gauges_rmse_m": live_rmse,
        "T4_roompot_mean_abs_q_closed_over_open": q_ratio,
        "T4_pass": q_ratio < 0.1,
        "n_zbndz": int(r_rt["ndx"] - r_rt["ndxi"]),
    }
    OUT_FIG.mkdir(parents=True, exist_ok=True)
    (OUT_FIG / "stage_b.json").write_text(json.dumps(result, indent=1) + "\n")

    gx, gy = state["ghost_xy"].T
    ia, ib, wa = dflowfm.boundary_weights(gx, gy, pli)
    pts = forcing_window(str(ref), str(ref + pd.Timedelta("1h")))["boundary"].to_dataset()
    MAP_FILE.parent.mkdir(parents=True, exist_ok=True)
    MAP_FILE.write_text(json.dumps({
        "description": "zbndz index i -> water level = w_a * master[a] + (1 - w_a) * master[b], "
                       "with master = /boundary water_level at bnd_point a, b; linear along "
                       "sea.pli as D-Flow FM's EC module. Boundary cells are flow nodes "
                       "ndxi + i (checked in Stage B, T3).",
        "grid": "data/model/dflowfm/zeeland_net.nc", "ndxi": int(r_rt["ndxi"]),
        "master_bnd_point": [int(v) for v in pts["bnd_point"].values],
        "pli_xy": pli.round(1).tolist(),
        "zbndz": [{"i": i, "x": round(float(x), 1), "y": round(float(y), 1), "a": int(p),
                   "b": int(q), "w_a": round(float(w), 6)}
                  for i, (x, y, p, q, w) in enumerate(zip(gx, gy, ia, ib, wa, strict=True))],
    }, indent=1) + "\n")  # fmt: skip

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 6.5), sharex=True, layout="constrained")
    for r, lab in ((r_bc, "T1: .bc present"), (r_const, "T2: constant series"),
                   (r_rt, "T3: REALTIME")):  # fmt: skip
        ax1.plot(r["t"] / 3600, r["near"], label=lab)
    ax1.axhline(OVERRIDE, color="0.4", ls=":", lw=1)
    ax1.axvspan(T_TEST / 3600, (T_TEST + 6 * 3600) / 3600, color="0.9")
    ax1.set_ylabel("mean s1 next to boundary (m NAP)")
    ax1.legend(fontsize=8)
    ax1.set_title("zbndz set to 1.0 m through BMI in the grey window", fontsize=9, loc="left")
    ax2.plot(hb / 3600, q_open, label="gate open (standalone run)")
    ax2.plot(his_seconds(his(cases["gate"]), ref) / 3600, q_closed, label="closed through BMI")
    ax2.axvspan(T_TEST / 3600, (T_TEST + 6 * 3600) / 3600, color="0.9")
    ax2.set_ylabel("Roompot discharge (m3/s)")
    ax2.set_xlabel(f"hours since {a.start}")
    ax2.legend(fontsize=8)
    fig.savefig(OUT_FIG / "stage_b.png", dpi=110)
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
