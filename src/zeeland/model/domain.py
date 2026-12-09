"""Model domain from the merged bed level: tidal (active) cells and open boundary cells.

Tidal cells are surveyed water cells (vaklodingen, or EMODnet below NAP) below
`max_active_level` that connect to the open sea edges (flood fill). AHN cells are land by
definition, so polders behind dikes stay inactive even where the 50 m dikes have gaps.

Crests (config `domain.crests`): a 50 m cell is also land when any 5 m AHN value in it is above
`max_active_level`. Vaklodingen covers some closure dams and smooths them to +2 to +3 m NAP, so
without this the flood fill crossed the Brouwersdam, Philipsdam and Oesterdam into the
Grevelingen, Volkerak and Markiezaatsmeer. The Oosterscheldekering openings are exempt (its piers
stand above water every 45 m): cells within `exempt_buffer` of its OSM gate lines. Closure dams
are thus impermeable: right for tide and storm runs, not for overtopping or breach scenarios
(decision log 2026-12-09).

The result is coarsened to the model resolution. Model independent.

Usage: python -m zeeland.model.domain
Writes data/model/domain/domain_<res>m.nc and reports/figures/phase4/domain_<res>m.png.
"""

import logging
from pathlib import Path

import numpy as np
import rasterio
import xarray as xr
from scipy import ndimage

from zeeland.ingest.common import REPO_ROOT, source_dir
from zeeland.model.bathymetry import OUT_DIR as BATHY_DIR
from zeeland.model.bathymetry import SOURCES, Grid, ahn_max, load_config

log = logging.getLogger(__name__)

OUT_DIR = REPO_ROOT / "data" / "model" / "domain"


def edge_seeds(shape, x, y, open_boundary: dict) -> np.ndarray:
    """Mask of grid cells on the open edges: west column within west_y, top row within north_x."""
    seeds = np.zeros(shape, dtype=bool)
    y0, y1 = open_boundary["west_y"]
    seeds[:, 0] = (y[:, 0] >= y0) & (y[:, 0] <= y1)
    x0, x1 = open_boundary["north_x"]
    seeds[0, :] |= (x[0, :] >= x0) & (x[0, :] <= x1)
    return seeds


def tidal_cells(
    bed: np.ndarray, water: np.ndarray, seeds: np.ndarray, max_level: float
) -> np.ndarray:
    """Water cells below max_level connected (4-neighbour) to a wet seed cell."""
    labels, _ = ndimage.label(water & (bed < max_level))
    keep = np.unique(labels[seeds & (bed < 0)])
    return np.isin(labels, keep[keep > 0])


def exempt_cells(grid: Grid, buffer_m: float, crs: str) -> np.ndarray:
    """Cells within `buffer_m` of the Oosterscheldekering gate lines (OSM)."""
    import json

    from pyproj import Transformer
    from rasterio.features import rasterize
    from shapely.geometry import LineString, mapping

    path = source_dir("structures") / "osm" / "oosterscheldekering_gates.geojson"
    to_grid = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
    shapes = [
        mapping(LineString(np.column_stack(to_grid.transform(*np.asarray(c).T))).buffer(buffer_m))
        for c in (f["geometry"]["coordinates"] for f in json.loads(path.read_text())["features"]
                  if f["properties"]["kind"] == "gate")
    ]  # fmt: skip
    shape = (grid.height, grid.width)
    return rasterize(shapes, out_shape=shape, transform=grid.transform, all_touched=True) == 1


def coarsen(a: np.ndarray, factor: int, func) -> np.ndarray:
    h, w = a.shape[0] // factor, a.shape[1] // factor
    blocks = a[: h * factor, : w * factor].reshape(h, factor, w, factor)
    return func(blocks, axis=(1, 3))


def build(cfg: dict, bathy_dir: Path = BATHY_DIR) -> xr.Dataset:
    d = cfg["domain"]
    with rasterio.open(bathy_dir / "bed_level_nap.tif") as r:
        bed, transform, res = r.read(1), r.transform, r.res[0]
    with rasterio.open(bathy_dir / "bed_level_source.tif") as r:
        source = r.read(1)
    water = (source == SOURCES["vaklodingen"]) | ((source == SOURCES["emodnet"]) & (bed < 0))
    factor = int(round(d["resolution"] / res))
    if factor * res != d["resolution"]:
        raise ValueError("domain resolution must be a multiple of the bathymetry resolution")
    rows, cols = np.indices(bed.shape)
    x = transform.c + res * (cols + 0.5)
    y = transform.f - res * (rows + 0.5)
    seeds = edge_seeds(bed.shape, x, y, d["open_boundary"])
    if d.get("crests"):
        h, w = bed.shape
        extent = {"xmin": transform.c, "ymax": transform.f,
                  "xmax": transform.c + res * w, "ymin": transform.f - res * h}  # fmt: skip
        grid = Grid(extent, res, cfg["crs"])
        crest = ahn_max(grid) > d["max_active_level"]
        crest &= ~exempt_cells(grid, d["crests"]["exempt_buffer"], cfg["crs"])
        log.info("%d crest cells (AHN max > %s m NAP) set to land", crest.sum(),
                 d["max_active_level"])  # fmt: skip
        water &= ~crest
    tidal = tidal_cells(bed, water, seeds, d["max_active_level"])

    bed_m = coarsen(bed, factor, np.nanmean).astype("float32")
    wet_frac = coarsen(tidal.astype("float32"), factor, np.mean)
    active = wet_frac >= d["min_wet_fraction"]
    ny, nx = active.shape
    xc = transform.c + d["resolution"] * (np.arange(nx) + 0.5)
    yc = transform.f - d["resolution"] * (np.arange(ny) + 0.5)
    xx, yy = np.meshgrid(xc, yc)
    edge = edge_seeds(active.shape, xx, yy, d["open_boundary"])
    # Coarsening can cut off pieces; keep only those connected to the open boundary.
    labels, _ = ndimage.label(active)
    keep = np.unique(labels[active & edge])
    active = np.isin(labels, keep[keep > 0])
    boundary = active & edge
    log.info(
        "%d x %d cells, %d active (%.1f%%), %d open boundary cells",
        nx, ny, active.sum(), 100 * active.mean(), boundary.sum(),
    )  # fmt: skip
    return xr.Dataset(
        {
            "bed_level": (
                ("y", "x"),
                bed_m,
                {"units": "m", "datum": "NAP", "long_name": "bed level"},
            ),
            "wet_fraction": (("y", "x"), wet_frac.astype("float32"), {"long_name": "tidal share"}),
            "active": (("y", "x"), active.astype("int8"), {"long_name": "tidal cell (1)"}),
            "boundary": (
                ("y", "x"),
                boundary.astype("int8"),
                {"long_name": "open sea boundary (1)"},
            ),
        },
        coords={
            "x": ("x", xc, {"units": "m", "long_name": "x RD New cell centre"}),
            "y": ("y", yc, {"units": "m", "long_name": "y RD New cell centre"}),
        },
        attrs={
            "crs": cfg["crs"],
            "resolution_m": d["resolution"],
            "history": (
                "flood fill from open edges through 50 m water cells (vaklodingen, EMODnet < 0 "
                f"m NAP) below {d['max_active_level']} m NAP; model cell active if >= "
                f"{d['min_wet_fraction']:.0%} tidal and connected to the open boundary; bed "
                "level = mean of 50 m cells"
            ),
        },
    )


def plot(ds: xr.Dataset, path: Path) -> None:
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    ext = [ds.x.min() / 1e3, ds.x.max() / 1e3, ds.y.min() / 1e3, ds.y.max() / 1e3]
    fig, ax = plt.subplots(figsize=(8, 7), layout="constrained")
    bed = ds["bed_level"].where(ds["active"] == 1)
    im = ax.imshow(bed.clip(-40, 5), extent=ext, cmap="viridis", vmin=-40, vmax=5)
    by, bx = np.nonzero(ds["boundary"].values)
    ax.plot(
        ds.x.values[bx] / 1e3,
        ds.y.values[by] / 1e3,
        "s",
        ms=1.5,
        color="#D55E00",
        label="open boundary",
    )
    fig.colorbar(im, ax=ax, label="bed level of active cells [m NAP]")
    ax.set_title(f"Model domain, {int(ds.attrs['resolution_m'])} m cells")
    ax.set_xlabel("x RD [km]")
    ax.set_ylabel("y RD [km]")
    ax.legend(loc="lower right")
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=100)
    plt.close(fig)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = load_config()
    ds = build(cfg)
    res = cfg["domain"]["resolution"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ds.to_netcdf(OUT_DIR / f"domain_{res}m.nc")
    plot(ds, REPO_ROOT / "reports" / "figures" / "phase4" / f"domain_{res}m.png")


if __name__ == "__main__":
    main()
