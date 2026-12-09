"""D-Flow FM case for the Zeeland model from the grid and the master dataset (Phase 4, Stage A).

Inputs written into the case folder:
- `zeeland_net.nc`: grid and node bed levels from `zeeland.model.mesh`.
- `sea.pli` / `sea.bc`: water level boundary. The 16 master `/boundary` points (GTSM total
  water level, m NAP) are snapped onto the open edges of the grid (west x = xmin, north
  y = ymax) and given as time series. Time steps where any point is missing are left out;
  D-Flow FM interpolates linearly across them (at most 1 h, as for SFINCS).
- `scheldt.bc`: Scheldt discharge from master `/discharge` (Schelle, daily), as a lateral
  inflow at the grid cell nearest `scheldt_lateral_xy` (the grid ends at Doel; decision log).
- `zeeland_obs.xyn`: every validation gauge at the centre of the nearest cell whose bed is
  below `obs_max_bed` (spec: nearest wet cell).
- `barrier_dam.pli` / `barrier_structures.ini`: the Oosterscheldekering (`barrier()`), when
  `barrier` is set in the config.
- `zeeland.mdu`: written with HYDROLIB-core. Uniform Manning, CFL-limited time step, history
  every 10 min, map every 30 min, `BedlevType = 3`. Wetting and drying is always on in
  D-Flow FM.
Not yet included: ERA5 meteo (see reports/phase-4.md).

Usage:
    python -m zeeland.model.dflowfm --start 2019-03-01 --days 8 --case runs/dflowfm_stageA [--run]
`--run` runs the case with the standalone `dflowfm` in the pinned image
(environment/dflowfm.image).
"""

import argparse
import json
import logging
import os
import shutil
import subprocess
from pathlib import Path

import numpy as np
import pandas as pd
import xugrid as xu
import yaml
from hydrolib.core.dflowfm import (
    Boundary,
    ExtModel,
    FMModel,
    ForcingModel,
    Gate,
    Lateral,
    PolyFile,
    StructureModel,
    XYNModel,
)
from pyproj import Transformer
from shapely.geometry import LineString, Point
from shapely.ops import substring

from zeeland.ingest.common import REPO_ROOT, source_dir
from zeeland.master.io import forcing_window, validation_stations
from zeeland.model.bathymetry import load_config
from zeeland.model.mesh import NET_FILE
from zeeland.model.sfincs import boundary_series

log = logging.getLogger(__name__)

IMAGE_FILE = REPO_ROOT / "environment" / "dflowfm.image"
MDU = "zeeland.mdu"


def image() -> str:
    return IMAGE_FILE.read_text().strip()


def snap_to_edges(points: np.ndarray, extent: dict, open_boundary: dict) -> np.ndarray:
    """Move each boundary point onto the nearer open edge: west (x = xmin) or north (y = ymax).

    The first and last points are stretched to the ends of the open boundary (domain config),
    so the line covers every open edge cell.
    """
    p = points.astype(float).copy()
    west = np.abs(p[:, 0] - extent["xmin"]) < np.abs(p[:, 1] - extent["ymax"])
    p[west, 0] = extent["xmin"]
    p[~west, 1] = extent["ymax"]
    p[0, 1] = min(p[0, 1], open_boundary["west_y"][0])
    p[-1, 0] = max(p[-1, 0], open_boundary["north_x"][1])
    return p


def time_unit(ref: pd.Timestamp) -> str:
    return f"seconds since {ref:%Y-%m-%d %H:%M:%S}"


def series_forcing(name: str, quantity: str, unit: str, ref, times, values) -> dict:
    seconds = (pd.DatetimeIndex(times) - ref).total_seconds().to_numpy()
    return {
        "name": name,
        "function": "timeseries",
        "timeinterpolation": "linear",
        "quantityunitpair": [
            {"quantity": "time", "unit": time_unit(ref)},
            {"quantity": quantity, "unit": unit},
        ],
        "datablock": [[float(t), round(float(v), 4)] for t, v in zip(seconds, values, strict=True)],
    }


def face_centres(grid: xu.Ugrid2d, node_z: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Cell centres and cell bed level (mean of the node values, as BedlevType 3)."""
    fn = grid.face_node_connectivity
    valid = fn != grid.fill_value
    z = np.where(valid, node_z[np.where(valid, fn, 0)], 0.0).sum(1) / valid.sum(1)
    return grid.face_x, grid.face_y, z


def polyfile(lines: dict[str, np.ndarray]) -> PolyFile:
    return PolyFile(
        objects=[
            {
                "metadata": {"name": name, "n_rows": len(xy), "n_columns": 2},
                "points": [{"x": float(x), "y": float(y), "data": []} for x, y in xy],
            }
            for name, xy in lines.items()
        ]
    )


def barrier(crs: str) -> tuple[dict[str, np.ndarray], list[Gate]]:
    """Oosterscheldekering, open: thin dams along the barrier axis outside the three openings,
    and one gate structure per opening.

    Geometry from OpenStreetMap (`zeeland.ingest.osm_barrier`): each opening spans the gate
    end points projected onto the axis (the N57 road on the barrier). Values from
    `structures.yaml`:
    - flow width = gate count x net opening width (39.5 m);
    - sill level = -(gross flow area below NAP) / (62 x 39.5 m) = -7.17 m NAP for all
      openings, because per-opening sill levels are not published;
    - open gate: lower edge at the bottom of the upper beam (Hammen +0.8, others +1.0 m NAP),
      gate height up to the top of the beam (4.8 m). No horizontal opening between doors, so
      all flow passes between sill and beam.
    """
    raw = source_dir("structures")
    v = {k: x["value"] for k, x in yaml.safe_load((raw / "structures.yaml").read_text())
         ["oosterscheldekering"].items()}  # fmt: skip
    features = json.loads((raw / "osm" / "oosterscheldekering_gates.geojson").read_text())
    to_model = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    xy = lambda c: to_model.transform(*np.asarray(c).T)  # noqa: E731
    axis = next(f for f in features["features"] if f["properties"]["kind"] == "axis")
    axis = LineString(np.column_stack(xy(axis["geometry"]["coordinates"])))
    spans = {}
    for f in features["features"]:
        if f["properties"]["kind"] == "gate":
            ends = np.column_stack(xy(f["geometry"]["coordinates"]))
            s = [axis.project(Point(p)) for p in ends]
            lo, hi = spans.get(f["properties"]["opening"], (np.inf, -np.inf))
            spans[f["properties"]["opening"]] = (min(lo, *s), max(hi, *s))
    order = sorted(spans.items(), key=lambda kv: kv[1][0])
    cuts = [0.0] + [s for _, span in order for s in span] + [axis.length]
    pieces = [(a, b) for a, b in zip(cuts[0::2], cuts[1::2], strict=True) if b > a]
    dams = {f"barrier_dam_{i + 1}": np.asarray(substring(axis, a, b).coords)
            for i, (a, b) in enumerate(pieces)}  # fmt: skip
    sill = -v["gross_flow_area_below_nap"] / (v["gates_total"] * v["opening_width"])
    gates = []
    for name, (a, b) in spans.items():
        line = np.asarray(substring(axis, a, b).coords)
        beam = v["upper_beam_bottom_hammen" if name == "hammen" else
                 "upper_beam_bottom_roompot_schaar"]  # fmt: skip
        gates.append(
            Gate(
                id=f"osk_{name}",
                name=f"Oosterscheldekering {name}",
                type="gate",
                numcoordinates=len(line),
                xcoordinates=line[:, 0].tolist(),
                ycoordinates=line[:, 1].tolist(),
                crestwidth=v[f"gates_{name}"] * v["opening_width"],
                crestlevel=round(sill, 2),
                gateloweredgelevel=beam,
                gateheight=4.8,
                gateopeningwidth=0.0,
            )
        )
    return dams, gates


def obs_points(fx, fy, fz, x, y, max_bed: float) -> tuple[np.ndarray, np.ndarray]:
    ok = fz < max_bed
    cx, cy = fx[ok], fy[ok]
    i = (
        (cx[None] - np.asarray(x)[:, None]) ** 2 + (cy[None] - np.asarray(y)[:, None]) ** 2
    ).argmin(1)
    return cx[i], cy[i]


def write_case(case: Path, start: str, days: float, cfg: dict) -> Path:
    d = cfg["dflowfm"]["case"]
    case.mkdir(parents=True, exist_ok=True)
    ref = pd.Timestamp(start)
    end = ref + pd.Timedelta(days=days)
    uds = xu.open_dataset(NET_FILE)
    grid = uds.grid
    fx, fy, fz = face_centres(grid, uds[f"{grid.name}_node_z"].values)

    # Sea boundary
    forcing = forcing_window(str(ref), str(end + pd.Timedelta("1h")))
    points, wl = boundary_series(forcing["boundary"].to_dataset(), cfg["crs"])
    points = snap_to_edges(points, cfg["extent"], cfg["domain"]["open_boundary"])
    names = [f"sea_{i + 1:04d}" for i in range(len(points))]
    polyfile({"sea": points}).save(filepath=case / "sea.pli")
    sea_bc = ForcingModel(
        forcing=[
            series_forcing(n, "waterlevelbnd", "m", ref, wl["time"].values, wl.values[:, i])
            for i, n in enumerate(names)
        ]
    )
    sea_bc.filepath = Path("sea.bc")
    boundaries = [Boundary(quantity="waterlevelbnd", locationfile=Path("sea.pli"),
                           forcingfile=sea_bc)]  # fmt: skip

    # Scheldt discharge (daily values, covering the run window)
    q = forcing_window(str(ref - pd.Timedelta(days=2)), str(end + pd.Timedelta(days=2)))
    q = q["discharge"].to_dataset()
    q = q["water_volume_transport_in_river_channel"].sel(
        station=list(q["station_id"].values).index(d["scheldt_station"])
    )
    q = q.dropna("time")
    lx, ly = d["scheldt_lateral_xy"]
    j = int(np.argmin((fx - lx) ** 2 + (fy - ly) ** 2))
    if np.hypot(fx[j] - lx, fy[j] - ly) > 500 or fz[j] > 0:
        raise ValueError(f"no wet grid cell near the Scheldt lateral point ({lx}, {ly})")
    q_bc = ForcingModel(
        forcing=[
            series_forcing("scheldt", "lateral_discharge", "m3/s", ref, q["time"].values, q.values)
        ]  # fmt: skip
    )
    q_bc.filepath = Path("scheldt.bc")
    lateral = Lateral(
        id="scheldt",
        locationtype="2d",
        numcoordinates=1,
        xcoordinates=[float(fx[j])],
        ycoordinates=[float(fy[j])],
        discharge=q_bc,
    )
    ext = ExtModel(boundary=boundaries, lateral=[lateral])
    ext.filepath = Path("zeeland_bnd.ext")

    # Observation points
    st = validation_stations()
    ox, oy = obs_points(fx, fy, fz, st["x_rd"].values, st["y_rd"].values, d["obs_max_bed"])
    obs = XYNModel(
        points=[
            {"x": float(x), "y": float(y), "n": str(n)}
            for x, y, n in zip(ox, oy, st["station_id"].values, strict=True)
        ]
    )
    obs.filepath = Path("zeeland_obs.xyn")

    model = FMModel()
    model.geometry.netfile.filepath = Path(NET_FILE.name)
    model.geometry.bedlevtype = 3
    model.geometry.waterlevini = float(d["initial_water_level"])
    model.time.refdate = int(f"{ref:%Y%m%d}")
    model.time.tunit = "S"
    model.time.tstart = float((ref - ref.normalize()).total_seconds())
    model.time.tstop = model.time.tstart + days * 86400.0
    model.time.dtuser = 600.0
    model.time.dtmax = float(d["dt_max"])
    model.numerics.cflmax = float(d["cfl_max"])
    model.physics.uniffricttype = 1  # Manning
    model.physics.uniffrictcoef = float(d["manning"])
    model.external_forcing.extforcefilenew = ext
    if d.get("barrier"):
        dams, gates = barrier(cfg["crs"])
        dam_file = polyfile(dams)
        dam_file.save(filepath=case / "barrier_dam.pli")
        structures = StructureModel(structure=gates)
        structures.save(filepath=case / "barrier_structures.ini")
        model.geometry.thindamfile = [Path("barrier_dam.pli")]
        model.geometry.structurefile = [Path("barrier_structures.ini")]
    model.output.obsfile = [obs]
    model.output.hisinterval = [600.0]
    model.output.mapinterval = [1800.0]
    # Map output: single precision and only what the figures use (water level, depth, cell
    # velocity, time-step limiter). The full default set was 4 GB for 8 days.
    model.output.ncmapdataprecision = "single"
    for key in ("waterlevel_s0", "velocity_component_u0", "velocity_component_u1",
                "flow_flux_q1", "horizontal_viscosity_viu", "horizontal_diffusivity_diu",
                "taucurrent", "chezy"):  # fmt: skip
        setattr(model.output, f"wrimap_{key}", False)
    model.output.outputdir = Path("output")
    # Save each file on its own: a recursive save of the .mdu writes an empty network over
    # the grid file, so the grid is copied in last.
    model.filepath = case / MDU
    model.save(recurse=False)
    ext.save(filepath=case / ext.filepath, recurse=True)
    obs.save(filepath=case / obs.filepath)
    shutil.copy(NET_FILE, case / NET_FILE.name)
    log.info("wrote %s: %d cells, %d boundary points, %d gauges", case / MDU,
             grid.n_face, len(points), len(ox))  # fmt: skip
    return case / MDU


def run(case: Path, threads: int) -> None:
    subprocess.run(
        ["docker", "run", "--rm", "--user", f"{os.getuid()}:{os.getgid()}",
         "-e", f"OMP_NUM_THREADS={threads}", "-v", f"{case}:{case}", "-w", str(case),
         "--entrypoint", "dflowfm", image(), "--autostartstop", MDU],
        check=True,
    )  # fmt: skip


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--start", required=True)
    p.add_argument("--days", type=float, default=8)
    p.add_argument("--case", type=Path, required=True)
    p.add_argument("--run", action="store_true")
    p.add_argument("--threads", type=int, default=4)
    a = p.parse_args()
    case = a.case.resolve()
    write_case(case, a.start, a.days, load_config())
    if a.run:
        run(case, a.threads)


if __name__ == "__main__":
    main()
