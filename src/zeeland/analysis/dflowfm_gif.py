"""Light animated GIF of a D-Flow FM run's water level on the unstructured grid.

Each frame shows the water level per cell from the map output (cells drier than `dry_m` are
blank) and, below it, the Vlissingen water level, model (history output) against observed, with
a cursor at the frame time. When the case contains the Oosterscheldekering, its axis is drawn.
All frames share one palette of `colors` colours, which keeps the file small and stops colours
from flickering. This follows the recipe of the Phase 6 SFINCS GIFs.

Usage: python -m zeeland.analysis.dflowfm_gif runs/dflowfm_stageA_barrier [--hours 48]
           [--start 2019-03-06T00:00]
Writes reports/figures/phase4/<case>_water_level.gif (default: the last 48 h of the run).
"""

import argparse
import io
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import xarray as xr  # noqa: E402
from matplotlib.collections import PolyCollection  # noqa: E402
from matplotlib.colors import Normalize  # noqa: E402

from zeeland.ingest.common import REPO_ROOT  # noqa: E402
from zeeland.master.io import validation_stations  # noqa: E402

OUT = REPO_ROOT / "reports" / "figures" / "phase4"
LAND = "#e9e5da"
OBSERVED, MODEL, CURSOR, INK = "#333333", "#1f77b4", "#e8590c", "#222222"


def face_polygons(m: xr.Dataset) -> list[np.ndarray]:
    fn = m["mesh2d_face_nodes"].values
    fill = m["mesh2d_face_nodes"].attrs.get("_FillValue", -999)
    valid = ~np.isnan(fn) if fn.dtype.kind == "f" else fn != fill
    start = int(m["mesh2d_face_nodes"].attrs.get("start_index", 0))
    nx, ny = m["mesh2d_node_x"].values, m["mesh2d_node_y"].values
    polys = []
    for row, ok in zip(fn, valid, strict=True):
        idx = row[ok].astype(int) - start
        polys.append(np.column_stack([nx[idx], ny[idx]]) / 1e3)
    return polys


def barrier_lines(case: Path) -> list[np.ndarray]:
    """Polylines of the barrier (thin dams), in km, if the case has them."""
    pli = case / "barrier_dam.pli"
    if not pli.exists():
        return []
    lines, rows = [], pli.read_text().split("\n")
    i = 0
    while i < len(rows):
        if rows[i].strip() and not rows[i].lstrip()[0].isdigit() and not rows[i].startswith("#"):
            n = int(rows[i + 1].split()[0])
            xy = np.array([list(map(float, r.split()[:2])) for r in rows[i + 2 : i + 2 + n]])
            lines.append(xy / 1e3)
            i += 2 + n
        else:
            i += 1
    return lines


def map_gif(case: Path, start: str | None = None, hours: float = 48, width_px: int = 720,
            colors: int = 256, dry_m: float = 0.05, frame_ms: int = 120,
            out_dir: Path = OUT) -> Path:  # fmt: skip
    from PIL import Image

    case = Path(case)
    m = xr.open_dataset(case / "output" / "zeeland_map.nc")
    times = pd.DatetimeIndex(m["time"].values)
    t0 = pd.Timestamp(start) if start else times[-1] - pd.Timedelta(hours=hours)
    sel = (times >= t0) & (times <= t0 + pd.Timedelta(hours=hours))
    times = times[sel]
    s1 = m["mesh2d_s1"].isel(time=np.flatnonzero(sel)).values
    depth = m["mesh2d_waterdepth"].isel(time=np.flatnonzero(sel)).values
    polys = face_polygons(m)

    his = xr.open_dataset(case / "output" / "zeeland_his.nc")
    names = [n.decode().strip() if isinstance(n, bytes) else str(n).strip()
             for n in his["station_name"].values]  # fmt: skip
    model = (
        his["waterlevel"].isel({his["waterlevel"].dims[1]: names.index("vlissingen")}).to_series()
    )
    model = model[times[0] : times[-1]]
    st = validation_stations()
    i = list(map(str, st["station_id"].values)).index("vlissingen")
    obs = st["water_level"].isel(station=i).sel(time=slice(times[0], times[-1])).to_series()
    vx, vy = float(st["x_rd"][i]) / 1e3, float(st["y_rd"][i]) / 1e3

    wet_max = float(np.nanmax(np.where(depth >= dry_m, s1, np.nan)))
    norm = Normalize(-2.5, max(2.5, np.ceil(wet_max * 2) / 2))
    cmap = plt.get_cmap("viridis").copy()
    cmap.set_bad(LAND)

    dpi = 100
    fig = plt.figure(figsize=(width_px / dpi, width_px / dpi * 0.78), dpi=dpi, facecolor="white")
    ax = fig.add_axes([0.0, 0.27, 0.84, 0.66], facecolor=LAND)
    cax = fig.add_axes([0.86, 0.33, 0.025, 0.54])
    ts = fig.add_axes([0.09, 0.055, 0.88, 0.16])
    pc = PolyCollection(polys, cmap=cmap, norm=norm, edgecolors="face", linewidths=0.2,
                        antialiased=False)  # fmt: skip
    ax.add_collection(pc)
    xy = np.concatenate(polys)
    ax.set_xlim(xy[:, 0].min() - 1, xy[:, 0].max() + 1)
    ax.set_ylim(xy[:, 1].min() - 1, xy[:, 1].max() + 1)
    ax.set_aspect("equal")
    ax.set_xticks([])
    ax.set_yticks([])
    for line in barrier_lines(case):
        ax.plot(line[:, 0], line[:, 1], color=INK, lw=1.2)
    ax.scatter([vx], [vy], s=30, color="white", edgecolors=INK, zorder=3)
    ax.annotate("Vlissingen", (vx, vy), xytext=(5, 3), textcoords="offset points", fontsize=7)
    fig.colorbar(pc, cax=cax, label="Water level (m NAP)")
    title = fig.suptitle("", x=0.02, ha="left", fontsize=10)
    ts.plot(obs.index, obs, color=OBSERVED, lw=0.9, label="Observed")
    ts.plot(model.index, model, color=MODEL, lw=1.1, label="D-Flow FM")
    ts.set_ylabel("m NAP", fontsize=7)
    ts.tick_params(labelsize=7)
    ts.legend(loc="upper left", ncols=2, fontsize=7)
    ts.set_title("Vlissingen", fontsize=8)
    ts.margins(x=0)
    cursor = ts.axvline(times[0], color=CURSOR, lw=1.2)

    frames = []
    for k, t in enumerate(times):
        pc.set_array(np.ma.masked_where(depth[k] < dry_m, s1[k]))
        cursor.set_xdata([t, t])
        title.set_text(f"D-Flow FM water level, {t:%Y-%m-%d %H:%M} UTC ({case.name})")
        buf = io.BytesIO()
        fig.savefig(buf, format="png", dpi=dpi)
        frames.append(Image.open(buf).convert("RGB"))
    plt.close(fig)

    # One palette from a sample of frames, plus a block of the cursor colour so thin lines
    # keep it exactly.
    sample = frames[:: max(1, len(frames) // 8)]
    strip = Image.new("RGB", (frames[0].width, frames[0].height * (len(sample) + 1)))
    for j, f in enumerate(sample):
        strip.paste(f, (0, j * f.height))
    rgb = tuple(int(255 * c) for c in matplotlib.colors.to_rgb(CURSOR))
    strip.paste(rgb, (0, len(sample) * frames[0].height, frames[0].width, strip.height))
    palette = strip.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
    gif = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"{case.name}_water_level.gif"
    gif[0].save(path, save_all=True, append_images=gif[1:], duration=frame_ms, loop=0,
                optimize=True)  # fmt: skip
    return path


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("case", type=Path)
    p.add_argument("--start", default=None)
    p.add_argument("--hours", type=float, default=48)
    a = p.parse_args()
    path = map_gif(a.case, a.start, a.hours)
    print(f"wrote {path} ({path.stat().st_size / 1e6:.2f} MB)")


if __name__ == "__main__":
    main()
