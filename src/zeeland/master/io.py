"""Reader API for the master dataset, and the only writer for model runs.

Runs go to /runs/<run_id> only; observations and forcing groups are never written here.
"""

import hashlib
import re
from pathlib import Path

import numpy as np
import xarray as xr
import zarr

from zeeland.master.build import MASTER

RUN_ID = re.compile(r"^run_\d{8}_\d{3}$")  # run_YYYYMMDD_NNN


def open_master(path: Path = MASTER) -> xr.DataTree:
    return xr.open_datatree(path, engine="zarr", consolidated=True)


def _window(ds: xr.Dataset, start: str, end: str) -> xr.Dataset:
    """Time slice, start inclusive, end exclusive."""
    t = ds["time"]
    return ds.isel(time=((t >= np.datetime64(start)) & (t < np.datetime64(end))).values)


def validation_stations(path: Path = MASTER) -> xr.Dataset:
    st = open_master(path)["stations"].to_dataset()
    return st.isel(station=(st["role"] == "validation").values)


def forcing_window(start: str, end: str, path: Path = MASTER) -> xr.DataTree:
    """Model inputs for [start, end): boundary, meteo, discharge and forcing-role stations."""
    tree = open_master(path)
    st = tree["stations"].to_dataset()
    st = st.isel(station=(st["role"] == "forcing").values)
    return xr.DataTree.from_dict(
        {
            "/": xr.Dataset(attrs=dict(tree.attrs)),
            "/stations": _window(st, start, end),
            **{
                f"/{g}": _window(tree[g].to_dataset(), start, end)
                for g in ("boundary", "meteo", "discharge")
            },
        }
    )


def write_run(run_id: str, ds: xr.Dataset, provenance: dict, path: Path = MASTER) -> str:
    """Write a run to /runs/<run_id>; refuses bad or existing ids. Returns the group path."""
    if not RUN_ID.match(run_id):
        raise ValueError(f"run_id must match run_YYYYMMDD_NNN: {run_id!r}")
    root = zarr.open_group(str(path), mode="r")
    if run_id in root["runs"]:
        raise FileExistsError(f"/runs/{run_id} already exists in {path}")
    out = ds.copy()
    out.attrs = {
        **ds.attrs,
        **provenance,
        "run_id": run_id,
        "master_version": root.attrs["version"],
    }
    group = f"runs/{run_id}"
    out.to_zarr(path, group=group, mode="w-", zarr_format=2, consolidated=False)
    zarr.consolidate_metadata(str(path))
    return f"/{group}"


def group_checksum(group: str, path: Path = MASTER) -> str:
    """sha256 over every file of a Zarr group (names and bytes), e.g. to prove /stations is
    unchanged by a run (spec section 8)."""
    h = hashlib.sha256()
    root = Path(path) / group
    for f in sorted(p for p in root.rglob("*") if p.is_file()):
        h.update(str(f.relative_to(root)).encode())
        h.update(f.read_bytes())
    return h.hexdigest()
