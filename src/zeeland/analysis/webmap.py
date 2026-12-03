"""Interactive Leaflet map of the model data layers (Phase 6 dashboard page).

Usage: python -m zeeland.analysis.webmap [--runs run_id ...] [--field runs/<run_id> ...]
Writes reports/dashboard/map.html with map_data.js, layer images and a vendored copy of
Leaflet 1.9.4, so the page opens from disk without a server. Only the optional OpenStreetMap
basemap needs internet; every data layer is local.

Layers: bed level (m NAP) and its source, model domain and open boundary, boundary forcing
points (FES2014 M2/S2, mean level), validation gauges coloured by the skill of a selected run,
and with --field the modelled water level on the full grid as animations (one PNG per map
output time after the spin-up; dry cells transparent).
Rasters are reprojected to Web Mercator (EPSG:3857) so they line up with the basemap.
"""

import argparse
import json
import shutil
from pathlib import Path

import matplotlib as mpl
import numpy as np
import pandas as pd
import rasterio
import xarray as xr
from pyproj import Transformer
from rasterio.warp import Resampling, calculate_default_transform, reproject

from zeeland.analysis.figures import Run, field_norm, skill
from zeeland.ingest.common import REPO_ROOT
from zeeland.master.io import open_master
from zeeland.model.bathymetry import SOURCES

OUT = REPO_ROOT / "reports" / "dashboard"
BATHY = REPO_ROOT / "data" / "model" / "bathymetry"
DOMAIN = REPO_ROOT / "data" / "model" / "domain" / "domain_200m.nc"
LEAFLET = Path(__file__).with_name("assets") / "leaflet-1.9.4"
WEB = "EPSG:3857"

# Colour ramps (dataviz reference palette): bed level is diverging around 0 m NAP (water blue,
# land orange); sources take categorical slots 1-3 in fixed order.
BED_CMAP = mpl.colors.LinearSegmentedColormap.from_list(
    "bed", ["#0e3d7e", "#2370cd", "#84b9f3", "#cce3fd", "#efefef", "#f9a77d", "#c24f12"]
)
BED_NORM = mpl.colors.TwoSlopeNorm(vmin=-40.0, vcenter=0.0, vmax=10.0)
# Water level: sequential, distinct from the bed level ramp underneath (dry cells show the bed).
FIELD_CMAP = mpl.colormaps["viridis"]
DRY_M = 0.05  # water depth below which a cell is drawn as dry
SOURCE_COLORS = {"vaklodingen": "#257de0", "ahn": "#f47230", "emodnet": "#00b894"}
SOURCE_LABELS = {
    "vaklodingen": "Vaklodingen (RWS surveys)",
    "ahn": "AHN (land and dry flats)",
    "emodnet": "EMODnet (LAT to NAP via NLLAT2018)",
}


def to_web_png(data, transform, crs, rgba_fn, path: Path) -> list:
    """Reproject a 2-D array to Web Mercator, colour it, save as PNG.

    Returns Leaflet image bounds [[south, west], [north, east]].
    """
    h, w = data.shape
    left, top = transform @ (0, 0)
    right, bottom = transform @ (w, h)
    dst_t, dw, dh = calculate_default_transform(crs, WEB, w, h, left, bottom, right, top)
    out = np.full((dh, dw), np.nan, dtype="float32")
    reproject(
        data.astype("float32"),
        out,
        src_transform=transform,
        src_crs=crs,
        src_nodata=np.nan,
        dst_transform=dst_t,
        dst_crs=WEB,
        dst_nodata=np.nan,
        resampling=Resampling.nearest,
    )
    rgba = rgba_fn(out)
    rgba[np.isnan(out), 3] = 0.0
    mpl.image.imsave(path, rgba)
    (x0, y1), (x1, y0) = dst_t @ (0, 0), dst_t @ (dw, dh)
    lon, lat = Transformer.from_crs(WEB, "EPSG:4326", always_xy=True).transform([x0, x1], [y0, y1])
    return [[lat[0], lon[0]], [lat[1], lon[1]]]


def gradient(cmap, norm, ticks) -> dict:
    """Legend spec for a continuous ramp: CSS gradient stops and tick labels."""
    vals = np.linspace(norm.vmin, norm.vmax, 11)
    stops = [mpl.colors.to_hex(cmap(norm(v))) for v in vals]
    return {
        "stops": stops,
        "stop_pos": [100 * float(norm(v)) for v in vals],
        "ticks": [{"value": t, "pos": 100 * float(norm(t))} for t in ticks],
    }


def raster_layers(out: Path) -> dict:
    layers = {}
    with rasterio.open(BATHY / "bed_level_nap.tif") as r:
        bed, t, crs = r.read(1), r.transform, str(r.crs)
    layers["bed_level"] = {
        "image": "layers/bed_level.png",
        "bounds": to_web_png(
            bed, t, crs, lambda a: BED_CMAP(BED_NORM(a)), out / "layers" / "bed_level.png"
        ),
        "legend": gradient(BED_CMAP, BED_NORM, [-40, -20, -10, -5, 0, 5, 10]),
        "units": "m NAP",
    }
    with rasterio.open(BATHY / "bed_level_source.tif") as r:
        src = r.read(1).astype("float32")
    src[src == SOURCES["none"]] = np.nan
    table = np.zeros((max(SOURCES.values()) + 1, 4))
    for name, color in SOURCE_COLORS.items():
        table[SOURCES[name]] = mpl.colors.to_rgba(color)

    def src_rgba(a):
        idx = np.nan_to_num(a, nan=0).astype(int)
        return table[idx]

    layers["bed_source"] = {
        "image": "layers/bed_source.png",
        "bounds": to_web_png(src, t, crs, src_rgba, out / "layers" / "bed_source.png"),
        "classes": [{"label": SOURCE_LABELS[k], "color": c} for k, c in SOURCE_COLORS.items()],
    }
    with xr.open_dataset(DOMAIN) as d:
        active, boundary = d["active"].values, d["boundary"].values
        x, y, res = d["x"].values, d["y"].values, float(d.attrs["resolution_m"])
    dom = np.where(boundary == 1, 2.0, np.where(active == 1, 1.0, np.nan))
    dom_t = rasterio.transform.from_origin(x[0] - res / 2, y[0] + res / 2, res, res)
    colors = np.array(
        [[0, 0, 0, 0], mpl.colors.to_rgba("#257de0", 0.35), mpl.colors.to_rgba("#f47230", 1.0)]
    )
    layers["domain"] = {
        "image": "layers/domain.png",
        "bounds": to_web_png(
            dom,
            dom_t,
            "EPSG:28992",
            lambda a: colors[np.nan_to_num(a, nan=0).astype(int)],
            out / "layers" / "domain.png",
        ),
        "classes": [
            {
                "label": f"Active model cells ({int(active.sum()):,} x {res:.0f} m)",
                "color": "#257de0",
            },
            {"label": f"Open boundary cells ({int(boundary.sum())})", "color": "#f47230"},
        ],
    }
    return layers


def boundary_points() -> list:
    b = open_master()["boundary"].to_dataset()
    mean = b["water_level"].mean("time").values
    feats = []
    for p in range(b.sizes["bnd_point"]):
        amp = b["tide_amplitude"].isel(bnd_point=p)
        pha = b["tide_phase"].isel(bnd_point=p)
        feats.append(
            {
                "lat": float(b["lat"][p]),
                "lon": float(b["lon"][p]),
                "id": int(b["bnd_point"][p]),
                "M2_amp_m": float(amp.sel(constituent="M2")),
                "M2_phase_deg": float(pha.sel(constituent="M2")),
                "S2_amp_m": float(amp.sel(constituent="S2")),
                "S2_phase_deg": float(pha.sel(constituent="S2")),
                "mean_level_m": float(mean[p]),
                "gtsm_distance_km": float(b["gtsm_distance_km"][p]),
            }
        )
    return feats


def gauges(run_ids: list[str], out: Path) -> tuple[list, dict]:
    st = open_master()["stations"].to_dataset()
    feats = [
        {"id": str(s), "name": str(n), "lat": float(la), "lon": float(lo)}
        for s, n, la, lo in zip(
            st["station_id"].values,
            st["station_name"].values,
            st["lat"].values,
            st["lon"].values,
            strict=True,
        )
    ]
    runs = {}
    for run_id in run_ids:
        run = Run(run_id)
        table = skill(run)
        fig_dir = REPO_ROOT / "reports" / "figures" / run_id
        rel = Path("..") / "figures" / run_id
        per = {}
        for s, row in table.iterrows():
            ts = f"timeseries_{s}_springneap.png"
            per[s] = {k: (None if not np.isfinite(v) else float(v)) for k, v in row.items()}
            per[s]["figure"] = str(rel / ts) if (fig_dir / ts).exists() else None
        runs[run_id] = {
            "label": run.label(),
            "period": f"{run.model.index[0]:%Y-%m-%d} to {run.model.index[-1]:%Y-%m-%d}",
            "stations": per,
        }
    return feats, runs


def field_frames(run_dir: Path, out: Path) -> dict:
    """Water level on the full grid, one PNG per SFINCS map output time after the spin-up."""
    prov = json.loads((run_dir / "provenance.json").read_text())
    with xr.open_dataset(run_dir / "model" / "sfincs_map.nc") as ds:
        t0 = ds["time"].values[0] + np.timedelta64(int(prov["spinup_days"] * 86400), "s")
        ds = ds.sel(time=slice(t0, None))
        cx, cy = ds["corner_x"].values, ds["corner_y"].values
        transform = rasterio.transform.from_origin(
            float(cx[0, 0]),
            float(cy[-1, 0]),
            float(cx[0, 1] - cx[0, 0]),
            float(cy[1, 0] - cy[0, 0]),
        )  # rows run south to north in SFINCS output; flipped below
        norm = field_norm(float(ds["zs"].where(ds["h"] >= DRY_M).max()))
        frames, bounds = [], None
        (out / "layers" / "field" / run_dir.name).mkdir(parents=True, exist_ok=True)
        for k, t in enumerate(ds["time"].values):
            zs = ds["zs"].isel(time=k).values
            zs = np.where(ds["h"].isel(time=k).values < DRY_M, np.nan, zs)[::-1]
            name = f"layers/field/{run_dir.name}/zs_{k:03d}.png"
            bounds = to_web_png(
                zs, transform, "EPSG:28992", lambda a: FIELD_CMAP(norm(a)), out / name
            )
            frames.append({"time": f"{pd.Timestamp(t):%Y-%m-%d %H:%M}", "image": name})
    return {
        "run_id": run_dir.name,
        "label": prov.get("label", ""),
        "frames": frames,
        "bounds": bounds,
        "legend": gradient(FIELD_CMAP, norm, list(range(-2, int(norm.vmax) + 1))),
        "forcing": (
            "tide only"
            if prov.get("boundary", "").startswith("tide only")
            else "tide + surge, ERA5 wind and pressure"
        ),
        "dry_m": DRY_M,
    }


PAGE = Path(__file__).with_name("assets") / "map.html"  # template, __VERSION__ filled in


def build(
    run_ids: list[str], out: Path = OUT, fields: list[Path] = (), default_run: str | None = None
) -> Path:
    shutil.rmtree(out / "layers" / "field", ignore_errors=True)  # no frames of earlier runs
    (out / "layers").mkdir(parents=True, exist_ok=True)
    shutil.copytree(LEAFLET, out / "vendor" / LEAFLET.name, dirs_exist_ok=True)
    rasters = raster_layers(out)
    gauge_feats, runs = gauges(run_ids, out)
    data = {
        "rasters": rasters,
        "boundary": boundary_points(),
        "gauges": gauge_feats,
        "runs": runs,
        "default_run": default_run or (run_ids[-1] if run_ids else None),
        "fields": [field_frames(f, out) for f in fields],
    }
    (out / "map_data.js").write_text("window.MAPDATA = " + json.dumps(data) + ";\n")
    version = open_master().attrs["version"]
    (out / "map.html").write_text(PAGE.read_text().replace("__VERSION__", f"v{version}"))
    return out / "map.html"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", nargs="*", help="run ids for gauge skill (default: all)")
    parser.add_argument(
        "--field",
        type=Path,
        nargs="*",
        default=[],
        help="run folders with 10-min map output to animate (runs/<run_id> ...)",
    )
    args = parser.parse_args()
    run_ids = args.runs if args.runs is not None else sorted(open_master()["runs"].children)
    print(f"wrote {build(run_ids, fields=args.field)}")


if __name__ == "__main__":
    main()
