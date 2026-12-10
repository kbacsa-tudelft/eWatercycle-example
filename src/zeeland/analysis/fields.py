"""Model map output on a regular grid, for figures, GIFs and the web map (Phase 6).

`load_map(run_dir)` returns the same layout for both models: variables `zs` (water level, m
NAP), `h` (depth, m) and, when written, `u`, `v` (velocity, m/s) on dims (time, n, m), with
rows south to north, plus `corner_x` / `corner_y` (n + 1, m + 1) of the cell corners.

- SFINCS: `model/sfincs_map.nc` as written (already on the regular 200 m grid).
- D-Flow FM: `model/output/zeeland_map.nc`, sampled onto the 200 m domain grid: each active
  domain cell takes the D-Flow FM cell nearest its centre (cells are 100-800 m). Inactive
  domain cells are empty (NaN).
"""

from pathlib import Path

import numpy as np
import xarray as xr
from scipy.spatial import cKDTree

from zeeland.ingest.common import REPO_ROOT

DOMAIN = REPO_ROOT / "data" / "model" / "domain" / "domain_200m.nc"


def map_file(run_dir: Path) -> Path:
    for path in (
        run_dir / "model" / "sfincs_map.nc",
        run_dir / "model" / "output" / "zeeland_map.nc",
    ):
        if path.exists():
            return path
    raise FileNotFoundError(f"no map output in {run_dir / 'model'}")


def load_map(run_dir: Path, domain_path: Path = DOMAIN) -> xr.Dataset:
    path = map_file(Path(run_dir))
    if path.name == "sfincs_map.nc":
        return xr.open_dataset(path)
    return dflowfm_on_grid(xr.open_dataset(path, chunks={"time": 1}), xr.open_dataset(domain_path))


def dflowfm_on_grid(m: xr.Dataset, domain: xr.Dataset) -> xr.Dataset:
    """D-Flow FM face values on the domain grid (nearest face to each active cell centre).
    Lazy: the map file is read one time step at a time when values are used."""
    d = domain.isel(y=slice(None, None, -1))  # rows south to north, as SFINCS
    xx, yy = np.meshgrid(d["x"].values, d["y"].values)
    active = d["active"].values == 1
    tree = cKDTree(np.column_stack([m["mesh2d_face_x"].values, m["mesh2d_face_y"].values]))
    _, face = tree.query(np.column_stack([xx.ravel(), yy.ravel()]))
    index = xr.DataArray(face.reshape(active.shape), dims=("n", "m"))
    mask = xr.DataArray(active, dims=("n", "m"))
    names = {"zs": "mesh2d_s1", "h": "mesh2d_waterdepth", "u": "mesh2d_ucx", "v": "mesh2d_ucy"}
    data = {
        out: m[var].isel(mesh2d_nFaces=index).where(mask).astype("float32").drop_vars(
            [c for c in m[var].coords if c != "time"], errors="ignore")
        for out, var in names.items() if var in m
    }  # fmt: skip
    res = float(domain.attrs["resolution_m"])
    cx = np.append(d["x"].values - res / 2, d["x"].values[-1] + res / 2)
    cy = np.append(d["y"].values - res / 2, d["y"].values[-1] + res / 2)
    cxx, cyy = np.meshgrid(cx, cy)
    return xr.Dataset(
        data,
        coords={"corner_x": (("n1", "m1"), cxx), "corner_y": (("n1", "m1"), cyy)},
        attrs={"source": "D-Flow FM map output on the 200 m domain grid (nearest cell)"},
    )
