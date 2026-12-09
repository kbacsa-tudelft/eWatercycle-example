"""Merged bed level (m NAP) on a regular RD New grid, model independent.

Priority per cell: vaklodingen (latest survey since `min_survey_year`), then AHN (land and dry
flats), then EMODnet converted from LAT to NAP with NLLAT2018. Raw files are only read.

Usage: python -m zeeland.model.bathymetry
Writes data/model/bathymetry/: bed_level_nap.tif, bed_level_source.tif (0 none, 1 vaklodingen,
2 AHN, 3 EMODnet), vaklodingen_year.tif, summary.json.
"""

import json
import logging
from datetime import UTC, datetime
from pathlib import Path

import numpy as np
import pandas as pd
import rasterio
import xarray as xr
import yaml
from affine import Affine
from pyproj import Transformer
from rasterio.warp import Resampling, reproject
from rasterio.windows import from_bounds
from scipy.interpolate import LinearNDInterpolator, NearestNDInterpolator

from zeeland.ingest.common import RAW_DIR, REPO_ROOT

log = logging.getLogger(__name__)

CONFIG = Path(__file__).with_name("config.yaml")
OUT_DIR = REPO_ROOT / "data" / "model" / "bathymetry"
SOURCES = {"none": 0, "vaklodingen": 1, "ahn": 2, "emodnet": 3}


class Grid:
    """Target grid: north-up, cell size `res`, origin at (xmin, ymax)."""

    def __init__(self, extent: dict, res: float, crs: str):
        self.res, self.crs = res, crs
        self.bounds = (extent["xmin"], extent["ymin"], extent["xmax"], extent["ymax"])
        self.width = int(round((extent["xmax"] - extent["xmin"]) / res))
        self.height = int(round((extent["ymax"] - extent["ymin"]) / res))
        self.transform = Affine(res, 0, extent["xmin"], 0, -res, extent["ymax"])

    def empty(self, dtype="float32", fill=np.nan) -> np.ndarray:
        return np.full((self.height, self.width), fill, dtype=dtype)

    def centres(self) -> tuple[np.ndarray, np.ndarray]:
        cols, rows = np.meshgrid(np.arange(self.width), np.arange(self.height))
        x, y = self.transform @ (cols + 0.5, rows + 0.5)
        return x, y


def warp_into(
    grid: Grid,
    dst: np.ndarray,
    src: np.ndarray,
    src_transform: Affine,
    src_crs: str,
    resampling: Resampling,
) -> None:
    """Reproject `src` onto the grid and fill cells of `dst` that are still NaN."""
    height, width = src.shape
    left, top = src_transform @ (0, 0)
    right, bottom = src_transform @ (width, height)
    if src_crs == grid.crs:
        xmin, xmax = max(min(left, right), grid.bounds[0]), min(max(left, right), grid.bounds[2])
        ymin, ymax = max(min(top, bottom), grid.bounds[1]), min(max(top, bottom), grid.bounds[3])
        if xmin >= xmax or ymin >= ymax:
            return  # no overlap with the grid
        window = from_bounds(xmin, ymin, xmax, ymax, grid.transform)
        window = window.round_offsets().round_lengths()
        rows = slice(max(window.row_off, 0), min(window.row_off + window.height, grid.height))
        cols = slice(max(window.col_off, 0), min(window.col_off + window.width, grid.width))
    else:
        rows, cols = slice(0, grid.height), slice(0, grid.width)
    out = np.full((rows.stop - rows.start, cols.stop - cols.start), np.nan, dtype="float32")
    sub_transform = grid.transform @ Affine.translation(cols.start, rows.start)
    reproject(
        src.astype("float32"),
        out,
        src_transform=src_transform,
        src_crs=src_crs,
        src_nodata=np.nan,
        dst_transform=sub_transform,
        dst_crs=grid.crs,
        dst_nodata=np.nan,
        resampling=resampling,
    )
    view = dst[rows, cols]
    fill = np.isnan(view) & ~np.isnan(out)
    view[fill] = out[fill]


def vaklodingen(grid: Grid, min_year: int, raw_dir: Path = RAW_DIR):
    """Latest surveyed bed level since min_year and its survey year, on the grid."""
    z_out, year_out = grid.empty(), grid.empty()
    for f in sorted((raw_dir / "vaklodingen").glob("*.nc")):
        with xr.open_dataset(f) as ds:
            ds = ds.sel(time=ds["time"].dt.year >= min_year)
            if ds.sizes["time"] == 0:
                continue
            z = ds["z"].load()
            years = xr.where(z.notnull(), ds["time"].dt.year, np.nan)
            latest = z.ffill("time").isel(time=-1).values
            year = years.max("time").values
            x, y = ds["x"].values, ds["y"].values
        dx, dy = float(x[1] - x[0]), float(y[1] - y[0])
        # Rows must run north to south for a north-up transform.
        if dy > 0:
            latest, year, dy = latest[::-1], year[::-1], -dy
        top = float(max(y[0], y[-1])) - dy / 2  # dy < 0
        transform = Affine(dx, 0, float(x[0]) - dx / 2, 0, dy, top)
        warp_into(grid, z_out, latest, transform, grid.crs, Resampling.average)
        warp_into(grid, year_out, year, transform, grid.crs, Resampling.max)
    year_out[np.isnan(z_out)] = np.nan
    return z_out, year_out


def ahn(grid: Grid, min_valid: float, raw_dir: Path = RAW_DIR) -> np.ndarray:
    """AHN DTM block-averaged to the grid; cells with < min_valid data stay NaN."""
    out = grid.empty()
    for f in sorted((raw_dir / "ahn").glob("*.tif")):
        with rasterio.open(f) as r:
            z = r.read(1).astype("float32")
            z[(z == r.nodata) | (np.abs(z) > 1e4)] = np.nan
            valid = (~np.isnan(z)).astype("float32")
            mean, frac = grid.empty(), grid.empty()
            warp_into(grid, mean, z, r.transform, grid.crs, Resampling.average)
            warp_into(grid, frac, valid, r.transform, grid.crs, Resampling.average)
        keep = np.isnan(out) & (frac >= min_valid)
        out[keep] = mean[keep]
    return out


def ahn_max(grid: Grid, raw_dir: Path = RAW_DIR) -> np.ndarray:
    """Highest AHN DTM value (5 m) in each grid cell, NaN without AHN data. Used to find dam,
    dike and quay crests that the block-averaged bed level smooths away."""
    out = grid.empty()
    for f in sorted((raw_dir / "ahn").glob("*.tif")):
        with rasterio.open(f) as r:
            z = r.read(1).astype("float32")
            z[(z == r.nodata) | (np.abs(z) > 1e4)] = np.nan
            if np.isnan(z).all():
                continue
            warp_into(grid, out, z, r.transform, grid.crs, Resampling.max)
    return out


def nllat_on_grid(grid: Grid, raw_dir: Path = RAW_DIR) -> np.ndarray:
    """NAP height above LAT (m) at grid centres: linear inside the NLLAT points, nearest outside."""
    pts = pd.read_csv(raw_dir / "nllat" / "nllat2018_points.csv")
    to_rd = Transformer.from_crs("EPSG:4326", grid.crs, always_xy=True)
    px, py = to_rd.transform(pts["lon"].to_numpy(), pts["lat"].to_numpy())
    xy = np.c_[px, py]
    x, y = grid.centres()
    val = LinearNDInterpolator(xy, pts["nap_above_lat_m"].to_numpy())(x, y)
    gap = np.isnan(val)
    val[gap] = NearestNDInterpolator(xy, pts["nap_above_lat_m"].to_numpy())(x[gap], y[gap])
    return val.astype("float32"), float(gap.mean())


def emodnet(grid: Grid, nap_above_lat: np.ndarray, raw_dir: Path = RAW_DIR) -> np.ndarray:
    """EMODnet DTM bilinear onto the grid; sea cells (below 0 m LAT) converted LAT -> NAP.

    EMODnet's land values are not relative to LAT, so they are left unchanged.
    """
    out = grid.empty()
    with rasterio.open(raw_dir / "emodnet" / "emodnet__mean_2022.tif") as r:
        z = r.read(1).astype("float32")
        if r.nodata is not None:
            z[z == r.nodata] = np.nan
        warp_into(grid, out, z, r.transform, str(r.crs), Resampling.bilinear)
    return np.where(out < 0, out - nap_above_lat, out)


def load_config(path: Path = CONFIG) -> dict:
    return yaml.safe_load(path.read_text())


def build(cfg: dict, raw_dir: Path = RAW_DIR):
    b = cfg["bathymetry"]
    grid = Grid(cfg["extent"], b["resolution"], cfg["crs"])
    log.info("grid %d x %d cells at %s m", grid.width, grid.height, grid.res)
    log.info("vaklodingen")
    z_vak, year = vaklodingen(grid, b["min_survey_year"], raw_dir)
    log.info("AHN")
    z_ahn = ahn(grid, b["min_valid_fraction"], raw_dir)
    log.info("EMODnet + NLLAT2018")
    sep, extrapolated = nllat_on_grid(grid, raw_dir)
    z_emo = emodnet(grid, sep, raw_dir)

    bed, source = grid.empty(), grid.empty("uint8", SOURCES["none"])
    for name, layer in (("vaklodingen", z_vak), ("ahn", z_ahn), ("emodnet", z_emo)):
        fill = np.isnan(bed) & ~np.isnan(layer)
        bed[fill] = layer[fill]
        source[fill] = SOURCES[name]

    counts = {k: int((source == v).sum()) for k, v in SOURCES.items()}
    years = pd.Series(year[~np.isnan(year)].astype(int)).value_counts().sort_index()
    summary = {
        "created": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "grid": {"crs": grid.crs, "bounds": grid.bounds, "resolution_m": grid.res},
        "cells": {"total": grid.width * grid.height, **counts},
        "vaklodingen_survey_years": {str(k): int(v) for k, v in years.items()},
        "nllat_nearest_extrapolated_fraction": round(extrapolated, 4),
        "history": [
            f"vaklodingen: latest valid survey per 20 m cell since {b['min_survey_year']}, "
            "averaged to the grid (NAP assumed for the 'geoid' attribute, see decision log)",
            f"ahn: 5 m DTM averaged to the grid where >= {b['min_valid_fraction']:.0%} of the "
            "5 m cells have data (NAP)",
            "emodnet: 2022 DTM bilinear to the grid; sea cells (< 0 m LAT): NAP = LAT "
            "elevation - NLLAT2018 (linear between NLLAT points, nearest outside); land cells "
            "unchanged",
            "priority: vaklodingen > ahn > emodnet",
        ],
    }
    return grid, bed, source, year, summary


def write(grid: Grid, bed, source, year, summary, out_dir: Path = OUT_DIR) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    profile = {
        "driver": "GTiff",
        "width": grid.width,
        "height": grid.height,
        "count": 1,
        "crs": grid.crs,
        "transform": grid.transform,
        "compress": "deflate",
        "tiled": True,
    }
    layers = {
        "bed_level_nap.tif": (bed, "float32", np.nan, "bed level, m NAP, positive up"),
        "bed_level_source.tif": (source, "uint8", None, json.dumps(SOURCES)),
        "vaklodingen_year.tif": (year, "float32", np.nan, "vaklodingen survey year per cell"),
    }
    for name, (data, dtype, nodata, description) in layers.items():
        with rasterio.open(out_dir / name, "w", dtype=dtype, nodata=nodata, **profile) as dst:
            dst.write(data.astype(dtype), 1)
            dst.update_tags(description=description, history="; ".join(summary["history"]))
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    grid, bed, source, year, summary = build(load_config())
    write(grid, bed, source, year, summary)
    print(json.dumps({k: summary[k] for k in ("cells", "vaklodingen_survey_years")}, indent=1))


if __name__ == "__main__":
    main()
