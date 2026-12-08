"""Smoke test of the D-Flow FM image on a tiny box case (plan step 4).

    python scripts/dflowfm_box.py make <dir>              # write the case
    python scripts/dflowfm_box.py check <image> [--dir D]  # run it standalone and through BMI

Case: 10 x 3 km basin, 500 m cells, flat bed at -10 m. The west side has a water level boundary
with a 1 m M2-like sine as a time series, run for 2 days. Three observation points lie on the
centre line.

The check runs the same case twice with the same image:
- standalone: `dflowfm --autostartstop`, which writes his output every 10 min;
- through grpc4bmi: `update_until` every 10 min, then `s1` read at the observation cells.

Pass:
- the two runs agree to 1e-6 m (spec Phase 4, Stage C);
- `zbndz` can be read, then set and read back;
- no container is left after `finalize()`.
"""

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
import xarray as xr
from hydrolib.core.dflowfm import (
    Boundary,
    ExtModel,
    FMModel,
    ForcingModel,
    Network,
    ObservationPointModel,
    PolyFile,
)

LENGTH, WIDTH, DX = 10_000.0, 3_000.0, 500.0
DURATION_S, OUTPUT_S = 2 * 86_400, 600
M2_PERIOD_S, AMPLITUDE_M = 44_712.0, 1.0
OBS = {
    "obs_west": (2_250.0, 1_250.0),
    "obs_mid": (4_750.0, 1_250.0),
    "obs_east": (8_750.0, 1_250.0),
}
TOLERANCE_M = 1e-6


def make_case(out: Path) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    network = Network()
    network.mesh2d_create_rectilinear_within_extent(extent=(0, 0, LENGTH, WIDTH), dx=DX, dy=DX)

    x = -DX / 4  # boundary line just outside the west edge
    pli = PolyFile(
        objects=[
            {
                "metadata": {"name": "west", "n_rows": 2, "n_columns": 2},
                "points": [
                    {"x": x, "y": -DX / 4, "data": []},
                    {"x": x, "y": WIDTH + DX / 4, "data": []},
                ],
            }
        ]
    )
    pli.save(filepath=out / "west.pli")
    times = np.arange(0, DURATION_S + OUTPUT_S, OUTPUT_S)
    level = AMPLITUDE_M * np.sin(2 * np.pi * times / M2_PERIOD_S)
    series = [
        {
            "name": f"west_{i:04d}",
            "function": "timeseries",
            "timeinterpolation": "linear",
            "quantityunitpair": [
                {"quantity": "time", "unit": "seconds since 2000-01-01 00:00:00"},
                {"quantity": "waterlevelbnd", "unit": "m"},
            ],
            "datablock": [[float(t), float(v)] for t, v in zip(times, level, strict=True)],
        }
        for i in (1, 2)
    ]
    bc = ForcingModel(forcing=series)
    bc.filepath = Path("west.bc")
    ext = ExtModel(
        boundary=[Boundary(quantity="waterlevelbnd", locationfile=Path("west.pli"), forcingfile=bc)]
    )
    ext.filepath = Path("box_bnd.ext")
    obs = ObservationPointModel(
        observationpoint=[{"name": n, "x": px, "y": py} for n, (px, py) in OBS.items()]
    )
    obs.filepath = Path("box_obs.ini")

    model = FMModel()
    model.geometry.netfile.network = network
    model.geometry.netfile.filepath = Path("box_net.nc")
    model.geometry.bedlevuni = -10.0
    model.geometry.bedlevtype = 3
    model.time.refdate = 20000101
    model.time.tunit = "S"
    model.time.tstart = 0.0
    model.time.tstop = float(DURATION_S)
    model.time.dtuser = float(OUTPUT_S)
    model.time.dtmax = 60.0
    model.physics.uniffricttype = 1  # Manning
    model.physics.uniffrictcoef = 0.024
    model.external_forcing.extforcefilenew = ext
    model.output.obsfile = [obs]
    model.output.hisinterval = [float(OUTPUT_S)]
    model.output.mapinterval = [3600.0]
    model.output.outputdir = Path("output")
    model.filepath = out / "box.mdu"
    model.save(recurse=True)
    return model.filepath


def run_standalone(image: str, case: Path) -> xr.Dataset:
    subprocess.run(
        ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
         "-v", f"{case}:{case}", "-w", str(case),
         "--entrypoint", "dflowfm", image, "--autostartstop", "box.mdu"],
        check=True,
    )  # fmt: skip
    his = next(case.glob("output/*_his.nc"))
    return xr.open_dataset(his).load()


def run_bmi(image: str, case: Path, times: np.ndarray) -> tuple[np.ndarray, dict]:
    from grpc4bmi.bmi_client_docker import BmiClientDocker

    model = BmiClientDocker(image, work_dir=str(case), delay=5, timeout=300)
    info = {}
    try:
        model.initialize(str(case / "box.mdu"))
        info["component"] = model.get_component_name()
        n = model.get_grid_size(0)
        xz, yz = model.get_grid_x(0, np.empty(n)), model.get_grid_y(0, np.empty(n))
        cells = np.array([np.argmin(np.hypot(xz - px, yz - py)) for px, py in OBS.values()])
        levels = []
        for t in times:
            model.update_until(float(t))
            levels.append(model.get_value_at_indices("s1", np.empty(len(cells)), cells))
        zb = model.get_value("zbndz", np.empty(model.get_var_nbytes("zbndz") // 8))
        model.set_value("zbndz", np.ones_like(zb))
        info["zbndz_size"] = zb.size
        info["zbndz_set_read_back"] = bool(
            np.allclose(model.get_value("zbndz", np.empty(zb.size)), 1.0)
        )
        model.finalize()
    finally:
        container = model.container
        del model
        try:
            container.stop()
            container.remove()
        except Exception:
            pass
    return np.array(levels), info


def check(image: str, workdir: Path | None) -> bool:
    root = workdir or Path(tempfile.mkdtemp(prefix="dflowfm_box_"))
    make_case(root / "standalone")
    shutil.copytree(root / "standalone", root / "bmi")
    his = run_standalone(image, root / "standalone")
    names = [s.decode().strip() if isinstance(s, bytes) else str(s).strip()
             for s in his["station_name"].values]  # fmt: skip
    order = [names.index(n) for n in OBS]
    seconds = (his["time"].values - np.datetime64("2000-01-01")) / np.timedelta64(1, "s")
    keep = seconds > 0
    expected = his["waterlevel"].values[keep][:, order]
    got, info = run_bmi(image, root / "bmi", seconds[keep])
    diff = float(np.abs(got - expected).max())
    left = subprocess.run(
        ["docker", "ps", "-aq", "--filter", f"ancestor={image}"],
        capture_output=True, text=True, check=True,
    ).stdout.split()  # fmt: skip
    print(f"case: {root}")
    print(f"component: {info['component']}")
    print(f"his times compared: {keep.sum()}, max |BMI - standalone| = {diff:.3e} m")
    print(f"tidal range at obs_east: {np.ptp(expected[:, -1]):.2f} m")
    print(f"zbndz: {info['zbndz_size']} values, set and read back: {info['zbndz_set_read_back']}")
    print(f"containers left: {len(left)}")
    ok = diff <= TOLERANCE_M and info["zbndz_set_read_back"] and not left
    print("PASS" if ok else "FAIL")
    return ok


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("make").add_argument("dir", type=Path)
    c = sub.add_parser("check")
    c.add_argument("image")
    c.add_argument("--dir", type=Path, default=None)
    a = p.parse_args()
    if a.cmd == "make":
        print(make_case(a.dir.resolve()))
    else:
        sys.exit(0 if check(a.image, a.dir.resolve() if a.dir else None) else 1)


if __name__ == "__main__":
    main()
