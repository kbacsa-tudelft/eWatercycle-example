"""Build the master dataset (Zarr, CF-1.10) from data/raw/ in one command.

Usage: python -m zeeland.master.build --version X.Y.Z [--output PATH]

Groups: /stations, /boundary, /meteo, /discharge, /runs (empty; written by Phase 5).
Refuses to overwrite a master that already holds runs.
"""

import argparse
import logging
import re
import shutil
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import xarray as xr
import yaml

from zeeland.ingest.common import RAW_DIR, REPO_ROOT
from zeeland.master import harmonize, qc

log = logging.getLogger(__name__)

CONFIG = Path(__file__).with_name("config.yaml")
MASTER = REPO_ROOT / "data" / "master" / "zeeland_master.zarr"
ROLES = {"forcing", "validation"}
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
TIME_UNITS = "minutes since 2018-01-01 00:00:00"


def load_config(path: Path = CONFIG) -> dict:
    return yaml.safe_load(path.read_text())


def check_roles(stations: dict) -> dict[str, str]:
    """Each station has exactly one role, forcing or validation; raises otherwise."""
    roles = {}
    for code, role in stations.items():
        values = {role} if isinstance(role, str) else set(role)
        if values == ROLES:
            raise ValueError(f"Station {code} is both forcing and validation")
        if len(values) != 1 or not values <= ROLES:
            raise ValueError(f"Station {code} needs exactly one role of {sorted(ROLES)}: {role}")
        roles[code] = values.pop()
    return roles


def boundary(cfg: dict, stations: xr.Dataset, raw_dir: Path) -> tuple[xr.Dataset, list[str]]:
    b = cfg["boundary"]
    lon, lat = harmonize.boundary_points(b["line"], b["spacing_km"])
    depth = harmonize.check_wet(lon, lat, raw_dir)
    idx, gtsm_ids, dist = harmonize.nearest_gtsm(lon, lat, raw_dir)
    if dist.max() > b["gtsm_max_distance_km"]:
        raise ValueError(f"Nearest GTSM point too far: {dist.max():.1f} km")

    refs = cfg["datum"]["gtsm_reference_gauges"]
    ref_lon = stations["lon"].sel(station=_station_index(stations, refs)).values
    ref_lat = stations["lat"].sel(station=_station_index(stations, refs)).values
    ref_idx, _, ref_dist = harmonize.nearest_gtsm(ref_lon, ref_lat, raw_dir)

    time = pd.DatetimeIndex(stations["time"].values)
    series = harmonize.gtsm_series(np.concatenate([idx, ref_idx]), time, raw_dir)
    gtsm, gtsm_ref = series[:, : len(idx)], series[:, len(idx) :]

    measured = {}
    for code in refs:
        s = stations.isel(station=_station_index(stations, [code])[0])
        level = s["water_level"].where(s["water_level_qc"] == qc.FLAGS["good"])
        measured[code] = pd.Series(level.values.astype(float), index=time)
    offset, per_gauge = harmonize.gtsm_nap_offset(
        measured, {c: gtsm_ref[:, k] for k, c in enumerate(refs)}
    )
    level = (gtsm + offset).T
    flags = np.stack(
        [
            qc.flag_series(
                pd.Series(row),
                spike_m=cfg["qc"]["spike_m"],
                spike_window=cfg["qc"]["spike_window"],
                flat_steps=cfg["qc"]["flat_steps"],
                valid_range=tuple(cfg["qc"]["valid_range_m"]),
            )
            for row in level
        ]
    )
    tide, tide_history = harmonize.fes_constituents(lon, lat, b["fes_version"], raw_dir)
    ds = xr.Dataset(
        {
            "water_level": (
                ("bnd_point", "time"),
                level.astype("float32"),
                {
                    "standard_name": "water_surface_height_above_reference_datum",
                    "long_name": "GTSMv3 total water level at the nearest GTSM point",
                    "units": "m",
                    "datum": "NAP",
                    "gtsm_to_nap_offset_m": round(offset, 4),
                    "ancillary_variables": "water_level_qc",
                    "coordinates": "lon lat",
                },
            ),
            "water_level_qc": (("bnd_point", "time"), flags, qc.flag_attrs("water_level")),
            **tide.data_vars,
        },
        coords={
            "bnd_point": (
                "bnd_point",
                np.arange(len(lon), dtype="int32"),
                {"long_name": "boundary point index"},
            ),
            "lon": (("bnd_point",), lon, {"standard_name": "longitude", "units": "degrees_east"}),
            "lat": (("bnd_point",), lat, {"standard_name": "latitude", "units": "degrees_north"}),
            "gtsm_station": (
                ("bnd_point",),
                gtsm_ids.astype("int32"),
                {"long_name": "GTSM station id of the nearest GTSM point"},
            ),
            "gtsm_distance_km": (
                ("bnd_point",),
                dist.astype("float32"),
                {"long_name": "distance to the nearest GTSM point", "units": "km"},
            ),
            "emodnet_bed_level_lat": (
                ("bnd_point",),
                depth.astype("float32"),
                {"long_name": "EMODnet bed level relative to LAT", "units": "m"},
            ),
            "time": stations["time"],
            "constituent": tide["constituent"],
        },
        attrs={
            "featureType": "timeSeries",
            "comment": "Provisional boundary line from config.yaml; replace in Phase 4.",
        },
    )
    per = ", ".join(f"{c} {v:+.3f}" for c, v in per_gauge.items())
    history = [
        f"gtsm: nearest GTSM point per boundary point (max {dist.max():.1f} km); GTSM model "
        f"MSL -> NAP by adding {offset:+.4f} m = mean(measured - GTSM) over {per} (nearest GTSM "
        f"points {ref_dist.max():.1f} km or closer); missing values kept as NaN and flagged",
        *tide_history,
    ]
    return ds, history


def _station_index(stations: xr.Dataset, codes: list[str]) -> list[int]:
    ids = list(stations["station_id"].values)
    return [ids.index(c) for c in codes]


def sources(raw_dir: Path) -> str:
    return ", ".join(
        str(p.relative_to(raw_dir.parent.parent)) for p in sorted(raw_dir.rglob("SOURCE.md"))
    )


def build(version: str, cfg: dict, raw_dir: Path = RAW_DIR) -> xr.DataTree:
    if not SEMVER.match(version):
        raise ValueError(f"Version must be semantic (X.Y.Z): {version}")
    roles = check_roles(cfg["stations"])
    period = cfg["period"]
    log.info("stations")
    st, h_st = harmonize.stations(roles, period, cfg["qc"], raw_dir)
    log.info("boundary (GTSM + FES; streams the FES archive)")
    bnd, h_bnd = boundary(cfg, st, raw_dir)
    log.info("meteo")
    met, h_met = harmonize.meteo(period, raw_dir)
    log.info("discharge")
    dis, h_dis = harmonize.discharge(period, raw_dir)

    now = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    history = [f"{now}: built by zeeland.master.build version {version}"]
    history += [f"{now}: {line}" for line in h_st + h_bnd + h_met + h_dis]
    root = xr.Dataset(
        attrs={
            "title": "Zeeland tidal model master dataset",
            "version": version,
            "created": now,
            "history": "\n".join(history),
            "Conventions": "CF-1.10",
            "references": "docs/spec.md; reports/phase-1.md; reports/decision_log.md",
            "sources": sources(raw_dir),
            "period": f"{period['start']} to {period['end']} (end exclusive), UTC",
        }
    )
    return xr.DataTree.from_dict(
        {
            "/": root,
            "/stations": st,
            "/boundary": bnd,
            "/meteo": met,
            "/discharge": dis,
            "/runs": xr.Dataset(),
        }
    )


def encoding(tree: xr.DataTree) -> dict:
    enc = {}
    for node in tree.subtree:
        if "time" in node.dataset.variables:
            enc[node.path] = {
                "time": {"units": TIME_UNITS, "calendar": "standard", "dtype": "int64"}
            }
    return enc


def has_runs(path: Path) -> bool:
    return (path / "runs").exists() and any(p.is_dir() for p in (path / "runs").iterdir())


def write(tree: xr.DataTree, path: Path = MASTER) -> None:
    if has_runs(path):
        raise RuntimeError(f"{path} holds runs; refusing to overwrite (build to a new path)")
    if path.exists():
        shutil.rmtree(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tree.to_zarr(path, mode="w-", zarr_format=2, consolidated=True, encoding=encoding(tree))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", required=True)
    parser.add_argument("--output", type=Path, default=MASTER)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    tree = build(args.version, load_config())
    write(tree, args.output)
    log.info("wrote %s (version %s)", args.output, args.version)


if __name__ == "__main__":
    main()
