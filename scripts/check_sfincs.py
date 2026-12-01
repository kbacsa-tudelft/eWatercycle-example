"""Check that the SFINCS images run on this machine (placeholder-model spike).

1. Plain image: runs SFINCS on a synthetic 20 km x 2 km channel forced by a 1 m M2-like tide
   at the west end, and checks that the tide reaches the east end.
2. BMI image (eWaterCycle's grpc4bmi server): initialize, a few updates, get_value, finalize.

Usage: python scripts/check_sfincs.py [--skip-bmi]
Case and output go to runs/sfincs_check/ (not tracked). Prints a hash of the rounded water
levels so the PC and the VM can be compared. Synthetic fixture only, no project data.
"""

import argparse
import hashlib
import os
import shutil
import subprocess
import time
from pathlib import Path

import numpy as np
import xarray as xr

REPO = Path(__file__).resolve().parents[1]
CASE = REPO / "runs" / "sfincs_check"
SFINCS_IMAGE = "deltares/sfincs-cpu:sfincs-v2.5.0-Hautacam"
BMI_IMAGE = "ghcr.io/ewatercycle/sfincs-bmiserver:sfincs-v2.0.2-blockhaus-release-q2-2023"

MMAX, NMAX, DX = 100, 10, 200.0  # 20 km x 2 km channel
DEPTH = -5.0  # m, flat bed
AMPLITUDE, PERIOD = 1.0, 12.42 * 3600  # m, s
DURATION = 24 * 3600  # s


def write_case(case: Path) -> None:
    if case.exists():
        shutil.rmtree(case)
    case.mkdir(parents=True)
    mask = np.ones((NMAX, MMAX), dtype=int)
    mask[:, 0] = 2  # water level boundary cells along the west edge
    np.savetxt(case / "sfincs.dep", np.full((NMAX, MMAX), DEPTH), fmt="%.2f")
    np.savetxt(case / "sfincs.msk", mask, fmt="%d")
    (case / "sfincs.bnd").write_text(f"{DX / 2:.1f} {NMAX * DX / 2:.1f}\n")
    t = np.arange(0, DURATION + 1, 600.0)
    np.savetxt(case / "sfincs.bzs", np.c_[t, AMPLITUDE * np.sin(2 * np.pi * t / PERIOD)], "%.4f")
    (case / "sfincs.obs").write_text(
        f'{DX * 1.5:.1f} {NMAX * DX / 2:.1f} "west"\n'
        f'{DX * (MMAX - 1.5):.1f} {NMAX * DX / 2:.1f} "east"\n'
    )
    inp = {
        "mmax": MMAX,
        "nmax": NMAX,
        "dx": DX,
        "dy": DX,
        "x0": 0,
        "y0": 0,
        "rotation": 0,
        "tref": "20190301 000000",
        "tstart": "20190301 000000",
        "tstop": "20190302 000000",
        "inputformat": "asc",
        "outputformat": "net",
        "depfile": "sfincs.dep",
        "mskfile": "sfincs.msk",
        "bndfile": "sfincs.bnd",
        "bzsfile": "sfincs.bzs",
        "obsfile": "sfincs.obs",
        "manning": 0.02,
        "alpha": 0.5,
        "advection": 0,
        "dtmapout": 3600,
        "dthisout": 600,
    }
    (case / "sfincs.inp").write_text("".join(f"{k:<16}= {v}\n" for k, v in inp.items()))


def run_plain(case: Path) -> None:
    uid = f"{os.getuid()}:{os.getgid()}"
    start = time.time()
    out = subprocess.run(
        ["docker", "run", "--rm", "-u", uid, "-v", f"{case}:/data", SFINCS_IMAGE],
        capture_output=True,
        text=True,
    )
    (case / "sfincs_stdout.txt").write_text(out.stdout + out.stderr)
    if out.returncode != 0:
        raise RuntimeError(f"SFINCS exited {out.returncode}; see {case}/sfincs_stdout.txt")
    with xr.open_dataset(case / "sfincs_his.nc") as his:
        zs = his["point_zs"].load()
    ranges = (zs.max("time") - zs.min("time")).values
    digest = hashlib.sha256(np.round(zs.values, 4).tobytes()).hexdigest()
    print(f"plain: ok in {time.time() - start:.1f} s, {zs.sizes['time']} output steps")
    print(f"plain: tidal range west {ranges[0]:.2f} m, east {ranges[1]:.2f} m (forced 2.00 m)")
    print(f"plain: sha256(zs rounded 1e-4) = {digest}")
    if not (np.isfinite(zs.values).all() and ranges.min() > 1.0):
        raise RuntimeError("Unexpected SFINCS result: tide did not propagate")


def run_bmi(case: Path) -> None:
    from grpc4bmi.bmi_client_docker import BmiClientDocker

    start = time.time()
    model = BmiClientDocker(
        image=BMI_IMAGE, work_dir=str(case), image_port=50051, user=os.getuid(), timeout=300
    )
    try:
        model.initialize(str(case / "sfincs.inp"))
        print(f"bmi: {model.get_component_name()}; outputs {list(model.get_output_var_names())}")
        t0 = model.get_current_time()
        for _ in range(10):
            model.update()
        zs = np.zeros(model.get_grid_size(model.get_var_grid("zs")))
        model.get_value("zs", zs)
        print(
            f"bmi: ok in {time.time() - start:.1f} s, time {t0} -> {model.get_current_time()} "
            f"{model.get_time_units()}, zs min/max {zs.min():.3f}/{zs.max():.3f} m"
        )
        model.finalize()
    finally:
        del model


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--skip-bmi", action="store_true")
    args = parser.parse_args()
    write_case(CASE / "plain")
    run_plain(CASE / "plain")
    if not args.skip_bmi:
        write_case(CASE / "bmi")
        run_bmi(CASE / "bmi")


if __name__ == "__main__":
    main()
