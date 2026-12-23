"""Standard figure set for one run (spec section 9), from the master dataset only.

Usage: python -m zeeland.analysis.figures --run <run_id>
       python -m zeeland.analysis.figures --compare <run_id> <run_id> [--labels A B]
--run writes reports/figures/<run_id>/:
  timeseries_<station>_springneap.png/.svg, timeseries_<station>_peak.png/.svg
  constituents.png, skill.csv, skill.md, skill_map.png, setup.png
--compare writes reports/figures/compare_<run_id>_vs_<run_id>/: m2_errors.png/.svg,
  comparison.csv, comparison.md (e.g. calibration vs validation, against the spec targets)
       python -m zeeland.analysis.figures --fields runs/<run_id>
       python -m zeeland.analysis.figures --storm <event>   (storm run + twin, surge)
       python -m zeeland.analysis.figures --gif runs/<run_id>   (light GIF of a field run)
--fields writes reports/figures/<run_id>/field_<moment>.png from a run folder with frequent map
  output (SFINCS sfincs_map.nc, or D-Flow FM output/zeeland_map.nc on the 200 m domain grid,
  `zeeland.analysis.fields`): water level at high water, low water, peak flood and peak ebb at
  Vlissingen, with depth-averaged velocity when the run wrote it.

Model water levels come from /runs/<run_id>, observations from /stations; the spin-up
(provenance attribute `spinup_days`, else the SFINCS config value) is left out everywhere.
Times are UTC, levels m NAP. Field maps need the model's map output, which the master does
not hold, so --fields reads a run folder.
"""

import argparse
from pathlib import Path

import matplotlib as mpl

mpl.use("Agg")  # files only; a GUI backend crashes when figures are made in a loop
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np
import pandas as pd
import xarray as xr

from zeeland.analysis.fields import load_map, map_file
from zeeland.analysis.harmonics import TARGETS, constituent_errors
from zeeland.analysis.validation import compare
from zeeland.ingest.common import REPO_ROOT
from zeeland.master.io import open_master
from zeeland.model.bathymetry import load_config

OUT = REPO_ROOT / "reports" / "figures"
DOMAIN = REPO_ROOT / "data" / "model" / "domain" / "domain_200m.nc"
SPRING_NEAP = pd.Timedelta(days=14.77)
# Spec section 8 acceptance targets (owner may tighten)
TARGET_M2_AMP_M, TARGET_M2_PHASE_DEG, TARGET_RMSE_M = 0.10, 10.0, 0.15
RMSE_GAUGES = ("vlissingen", "hansweert")

# Reference palette (dataviz skill, light surface), validated for CVD separation. Observed is
# the reference series and wears the primary ink; the model takes categorical slot 1.
INK, INK_2, GRID, SURFACE = "#191919", "#666666", "#e6e6e6", "#ffffff"
OBSERVED, MODEL = INK, "#257de0"
SERIES = ["#257de0", "#f47230", "#00b894", "#f2a600"]  # categorical slots 1-4, fixed order
DIVERGING = mpl.colors.LinearSegmentedColormap.from_list(
    "blue_gray_orange", ["#1757ac", "#84b9f3", "#efefef", "#f9a77d", "#c24f12"]
)


def style() -> None:
    mpl.rcParams.update(
        {
            "figure.facecolor": SURFACE,
            "axes.facecolor": SURFACE,
            "axes.edgecolor": INK_2,
            "axes.labelcolor": INK_2,
            "axes.titlecolor": INK,
            "axes.titlesize": 10,
            "axes.titlelocation": "left",
            "axes.labelsize": 9,
            "axes.grid": True,
            "axes.spines.top": False,
            "axes.spines.right": False,
            "grid.color": GRID,
            "grid.linewidth": 0.6,
            "xtick.color": INK_2,
            "ytick.color": INK_2,
            "xtick.labelsize": 8,
            "ytick.labelsize": 8,
            "legend.fontsize": 8,
            "legend.frameon": False,
            "lines.linewidth": 1.2,
            "savefig.dpi": 150,
            "savefig.bbox": "tight",
        }
    )


class Run:
    """Model and observed water level of one run after its spin-up, as (time x station)."""

    def __init__(self, run_id: str):
        tree = open_master()
        ds = tree[f"runs/{run_id}"].to_dataset().load()
        st = tree["stations"].to_dataset()
        self.run_id, self.attrs = run_id, dict(ds.attrs)
        spinup = float(ds.attrs.get("spinup_days", load_config()["sfincs"]["spinup_days"]))
        model = ds["water_level"].transpose("time", "station").to_pandas()
        model.columns = [str(s) for s in ds["station_id"].values]
        self.start = model.index[0] + pd.Timedelta(days=spinup)
        self.model = model[model.index >= self.start]
        names = [str(s) for s in st["station_id"].values]
        idx = [names.index(s) for s in self.model.columns]
        obs = st["water_level"].isel(station=idx).sel(time=slice(self.start, model.index[-1]))
        self.obs = pd.DataFrame(obs.values.T, index=obs["time"].values, columns=self.model.columns)
        self.station_name = dict(zip(names, map(str, st["station_name"].values), strict=True))
        xy = zip(ds["station_id"].values, ds["x_rd"].values, ds["y_rd"].values, strict=True)
        self.xy = {str(s): (float(x), float(y)) for s, x, y in xy}

    @property
    def long_enough_for_constituents(self) -> bool:
        return self.model.index[-1] - self.model.index[0] >= SPRING_NEAP

    def label(self) -> str:
        label = self.attrs.get("label") or self.attrs.get("roughness", "")
        return f"{self.run_id} {label}".strip()


def skill(run: Run) -> pd.DataFrame:
    """Per station: RMSE, bias, amplitude ratio, lag, and M2/S2/M4 errors when possible."""
    rows = {}
    for s in run.model.columns:
        r = compare(run.model[s], run.obs[s])
        row = {k: r[k] for k in ("rmse_m", "bias_m", "corr", "amplitude_ratio", "lag_min")}
        if run.long_enough_for_constituents:
            e = constituent_errors(run.model[s], run.obs[s])
            for c in TARGETS:
                row |= {
                    f"{c}_amp_obs_m": e[c]["amp_obs_m"],
                    f"{c}_amp_model_m": e[c]["amp_model_m"],
                    f"{c}_amp_err_m": e[c]["amp_err_m"],
                    f"{c}_phase_obs_deg": e[c]["phase_obs_deg"],
                    f"{c}_phase_model_deg": e[c]["phase_model_deg"],
                    f"{c}_phase_err_deg": e[c]["phase_err_deg"],
                }
        rows[s] = row
    return pd.DataFrame.from_dict(rows, orient="index").rename_axis("station_id")


def write_skill_table(table: pd.DataFrame, run: Run, out: Path) -> None:
    table.to_csv(out / "skill.csv", float_format="%.4f")
    cols = {"rmse_m": "RMSE (m)", "bias_m": "Bias (m)"}
    if "M2_amp_err_m" in table:
        cols["M2_amp_err_m"] = "M2 amplitude error (m)"
        cols["M2_phase_err_deg"] = "M2 phase error (deg)"
    md = table[list(cols)].rename(columns=cols)
    md.index = [run.station_name[s] for s in md.index]
    period = f"{run.model.index[0]:%Y-%m-%d %H:%M} to {run.model.index[-1]:%Y-%m-%d %H:%M} UTC"
    (out / "skill.md").write_text(
        f"# Skill: {run.label()}\n\nPeriod {period} (spin-up excluded). Errors are model minus "
        "observed; a negative phase error means the model tide is early.\n\n"
        + md.to_markdown(floatfmt=".2f")
        + "\n"
    )


def timeseries(run: Run, station: str, window: tuple, tag: str, out: Path) -> None:
    t0, t1 = window
    fig, ax = plt.subplots(figsize=(10, 3.2))
    obs, mod = run.obs[station][t0:t1], run.model[station][t0:t1]
    ax.plot(obs.index, obs, color=OBSERVED, lw=1.0, label="Observed")
    ax.plot(mod.index, mod, color=MODEL, lw=1.2, label=f"Model ({run.label()})")
    ax.set_ylabel("Water level (m NAP)")
    ax.set_xlabel("Time (UTC)")
    ax.set_title(f"{run.station_name[station]}: observed and modelled water level")
    ax.legend(loc="upper left", ncols=2, bbox_to_anchor=(0, 1.0))
    ax.margins(x=0)
    fig.autofmt_xdate()
    for ext in ("png", "svg"):
        fig.savefig(out / f"timeseries_{station}_{tag}.{ext}")
    plt.close(fig)


def constituents(table: pd.DataFrame, run: Run, out: Path) -> None:
    """Observed vs model amplitude and phase per gauge for M2, S2, M4 (dot plot)."""
    stations = list(table.index)
    names = [run.station_name[s] for s in stations]
    y = np.arange(len(stations))
    fig, axes = plt.subplots(2, len(TARGETS), figsize=(12, 6.5), sharey=True)
    for j, c in enumerate(TARGETS):
        for i, what in enumerate(("amp", "phase")):
            ax = axes[i, j]
            col = f"{c}_amp_{{}}_m" if what == "amp" else f"{c}_phase_{{}}_deg"
            o, m = table[col.format("obs")], table[col.format("model")]
            ax.hlines(y, np.minimum(o, m), np.maximum(o, m), color=GRID, lw=2, zorder=1)
            # Observed: open ring, model: filled dot, so neither hides the other when equal.
            ax.scatter(
                o,
                y,
                s=70,
                facecolors="none",
                edgecolors=OBSERVED,
                linewidths=1.5,
                label="Observed",
                zorder=3,
            )
            ax.scatter(m, y, s=30, color=MODEL, label="Model", zorder=2)
            ax.set_title(f"{c} {'amplitude' if what == 'amp' else 'phase'}")
            ax.set_xlabel("Amplitude (m)" if what == "amp" else "Phase lag, UTC (deg)")
            ax.grid(axis="y", visible=False)
    axes[0, 0].set_yticks(y, names)
    axes[0, 0].invert_yaxis()
    axes[0, 0].legend(loc="lower left", bbox_to_anchor=(0, 1.12), ncols=2)
    fig.suptitle(
        f"Tidal constituents, observed vs model: {run.label()}",
        x=0.01,
        ha="left",
        color=INK,
        fontsize=11,
    )
    fig.tight_layout()
    fig.savefig(out / "constituents.png")
    plt.close(fig)


def _domain_background(ax) -> None:
    with xr.open_dataset(DOMAIN) as d:
        active = d["active"].values.astype(bool)
        x, y = d["x"].values, d["y"].values
    res = float(x[1] - x[0])
    extent = (x[0] - res / 2, x[-1] + res / 2, y[-1] - res / 2, y[0] + res / 2)
    ax.imshow(
        np.where(active, 1.0, np.nan),
        extent=extent,
        cmap=mpl.colors.ListedColormap(["#dbe9f9"]),
        interpolation="nearest",
    )
    ax.set_aspect("equal")
    ax.set_xlabel("x RD New (m)")
    ax.set_ylabel("y RD New (m)")
    ax.grid(False)


def skill_map(table: pd.DataFrame, run: Run, out: Path) -> None:
    """Gauges coloured by M2 amplitude error (diverging) or, for short runs, by RMSE."""
    fig, ax = plt.subplots(figsize=(8, 6.8))
    _domain_background(ax)
    xs = [run.xy[s][0] for s in table.index]
    ys = [run.xy[s][1] for s in table.index]
    if "M2_amp_err_m" in table:
        v = table["M2_amp_err_m"] * 100
        lim = max(10.0, float(np.abs(v).max()))
        sc = ax.scatter(
            xs,
            ys,
            c=v,
            cmap=DIVERGING,
            vmin=-lim,
            vmax=lim,
            s=90,
            edgecolors=INK,
            linewidths=0.8,
            zorder=3,
        )
        label, title = "M2 amplitude error, model - observed (cm)", "M2 amplitude error"
        phase = table["M2_phase_err_deg"]
        values = [f"{_signed(e)} cm / {_signed(p)}°" for e, p in zip(v, phase, strict=True)]
    else:
        v = table["rmse_m"]
        sc = ax.scatter(
            xs, ys, c=v, cmap="Blues", vmin=0, s=90, edgecolors=INK, linewidths=0.8, zorder=3
        )
        label, title = "Water level RMSE (m)", "Water level RMSE"
        values = [f"{e:.2f} m" for e in v]
    for x, y, s, text in zip(xs, ys, table.index, values, strict=True):
        ax.annotate(
            f"{run.station_name[s]}\n{text}",
            (x, y),
            xytext=(6, 4),
            textcoords="offset points",
            fontsize=7,
            color=INK,
        )
    fig.colorbar(sc, ax=ax, shrink=0.6, label=label)
    ax.set_title(f"{title} per gauge: {run.label()}")
    fig.savefig(out / "skill_map.png")
    plt.close(fig)


def is_dflowfm(run: Run) -> bool:
    return str(run.attrs.get("model", "")).startswith("D-Flow FM")


def dflowfm_mesh() -> dict:
    """D-Flow FM grid of the Phase 4 case: cell polygons (m RD), cell bed level (mean of the
    node values, BedlevType 3) and cell size (square root of the cell area)."""
    import xugrid as xu

    from zeeland.model.dflowfm import face_centres
    from zeeland.model.mesh import NET_FILE

    uds = xu.open_dataset(NET_FILE)
    grid = uds.ugrid.grid
    _, _, z = face_centres(grid, uds[f"{grid.name}_node_z"].values)
    fn = grid.face_node_connectivity
    polys = [np.column_stack([grid.node_x[r[r != grid.fill_value]],
                              grid.node_y[r[r != grid.fill_value]]]) for r in fn]  # fmt: skip
    return {"polys": polys, "bed": z, "size": np.sqrt(grid.area)}


def setup(run: Run, out: Path) -> None:
    """Model grid and bed level, open boundary, master boundary points, gauges (and for D-Flow
    FM the Oosterscheldekering)."""
    if is_dflowfm(run):
        return setup_dflowfm(run, out)
    tree = open_master()
    bnd = tree["boundary"].to_dataset()
    from pyproj import Transformer

    bx, by = Transformer.from_crs("EPSG:4326", "EPSG:28992", always_xy=True).transform(
        bnd["lon"].values, bnd["lat"].values
    )
    with xr.open_dataset(DOMAIN) as d:
        d = d.load()
    x, y, res = d["x"].values, d["y"].values, float(d.attrs["resolution_m"])
    extent = (x[0] - res / 2, x[-1] + res / 2, y[-1] - res / 2, y[0] + res / 2)
    fig, ax = plt.subplots(figsize=(9, 7.5))
    bed = np.where(d["active"].values == 1, d["bed_level"].values, np.nan)
    im = ax.imshow(bed, extent=extent, cmap="Blues_r", vmin=-40, vmax=4, interpolation="nearest")
    yy, xx = np.nonzero(d["boundary"].values == 1)
    ax.scatter(x[xx], y[yy], s=2, color=SERIES[1], label="Open boundary cells", zorder=2)
    ax.scatter(
        bx,
        by,
        s=40,
        marker="s",
        color=SERIES[1],
        edgecolors=INK,
        linewidths=0.6,
        label="Boundary forcing points (master /boundary)",
        zorder=3,
    )
    gx = [run.xy[s][0] for s in run.model.columns]
    gy = [run.xy[s][1] for s in run.model.columns]
    ax.scatter(
        gx,
        gy,
        s=50,
        color=SURFACE,
        edgecolors=INK,
        linewidths=1.0,
        label="Validation gauges",
        zorder=4,
    )
    for s, gxx, gyy in zip(run.model.columns, gx, gy, strict=True):
        ax.annotate(
            run.station_name[s],
            (gxx, gyy),
            xytext=(6, 4),
            textcoords="offset points",
            fontsize=7,
            color=INK,
        )
    ax.set_aspect("equal")
    ax.set_xlabel("x RD New (m)")
    ax.set_ylabel("y RD New (m)")
    ax.grid(False)
    ax.legend(loc="lower right")
    fig.colorbar(im, ax=ax, shrink=0.6, label="Bed level (m NAP)")
    ax.set_title(
        f"Model setup: {int(d['active'].sum()):,} active cells of {res:.0f} m "
        "(Oosterscheldekering not represented)"
    )
    fig.savefig(out / "setup.png")
    plt.close(fig)


def _gauges_and_points(ax, run: Run) -> None:
    from pyproj import Transformer

    bnd = open_master()["boundary"].to_dataset()
    bx, by = Transformer.from_crs("EPSG:4326", "EPSG:28992", always_xy=True).transform(
        bnd["lon"].values, bnd["lat"].values
    )
    ax.scatter(bx, by, s=40, marker="s", color=SERIES[1], edgecolors=INK, linewidths=0.6,
               label="Boundary forcing points (master /boundary)", zorder=3)  # fmt: skip
    for s in run.model.columns:
        gx, gy = run.xy[s]
        ax.scatter(gx, gy, s=50, color=SURFACE, edgecolors=INK, linewidths=1.0, zorder=4,
                   label="Validation gauges" if s == run.model.columns[0] else None)  # fmt: skip
        ax.annotate(run.station_name[s], (gx, gy), xytext=(6, 4), textcoords="offset points",
                    fontsize=7, color=INK)  # fmt: skip


def setup_dflowfm(run: Run, out: Path) -> None:
    """D-Flow FM grid coloured by bed level, open boundary, boundary points, gauges and the
    Oosterscheldekering (thin dams and the three gate openings) when the run has it."""
    from matplotlib.collections import PolyCollection

    from zeeland.model.dflowfm import barrier

    cfg = load_config()
    mesh = dflowfm_mesh()
    fig, ax = plt.subplots(figsize=(9, 8))
    pc = PolyCollection(mesh["polys"], array=mesh["bed"], cmap="Blues_r", edgecolors="face",
                        linewidths=0.1)  # fmt: skip
    pc.set_clim(-40, 4)
    ax.add_collection(pc)
    xy = np.concatenate(mesh["polys"])
    ax.set_xlim(xy[:, 0].min() - 2000, xy[:, 0].max() + 2000)
    ax.set_ylim(xy[:, 1].min() - 2000, xy[:, 1].max() + 2000)
    e, ob = cfg["extent"], cfg["domain"]["open_boundary"]
    ax.plot([e["xmin"]] * 2, ob["west_y"], color=SERIES[1], lw=2.5, label="Open boundary", zorder=2)
    ax.plot(ob["north_x"], [e["ymax"]] * 2, color=SERIES[1], lw=2.5, zorder=2)
    _gauges_and_points(ax, run)
    has_barrier = "Oosterscheldekering" in str(run.attrs.get("barrier", ""))
    if has_barrier:
        dams, gates = barrier(cfg["crs"])
        for i, line in enumerate(dams.values()):
            ax.plot(line[:, 0], line[:, 1], color=INK, lw=2.0, zorder=5,
                    label="Oosterscheldekering: thin dam" if i == 0 else None)  # fmt: skip
        for i, g in enumerate(gates):
            ax.plot(g.xcoordinates, g.ycoordinates, color=SERIES[2], lw=3.5, zorder=6,
                    label="Oosterscheldekering: gate openings" if i == 0 else None)  # fmt: skip
    ax.set_aspect("equal")
    ax.set_xlabel("x RD New (m)")
    ax.set_ylabel("y RD New (m)")
    ax.grid(False)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.09), ncol=3, fontsize=8, frameon=False)
    fig.colorbar(pc, ax=ax, shrink=0.6, label="Bed level (m NAP)")
    fig.subplots_adjust(bottom=0.17)
    size = mesh["size"]
    ax.set_title(
        f"Model setup (D-Flow FM): {len(size):,} cells, {size.min():.0f}-{size.max():.0f} m (√area)"
        + (", Oosterscheldekering with 3 gate openings" if has_barrier else "")
    )
    fig.savefig(out / "setup.png")
    plt.close(fig)


def peak_window(run: Run, days: float = 3.0) -> tuple:
    """`days` around the highest observed level at Vlissingen (or the first gauge)."""
    s = "vlissingen" if "vlissingen" in run.obs else run.obs.columns[0]
    t = run.obs[s].idxmax()
    half = pd.Timedelta(days=days / 2)
    return max(t - half, run.model.index[0]), min(t + half, run.model.index[-1])


def _span(t0, t1) -> str:
    return f"{pd.Timestamp(t0):%Y-%m-%d %H:%M} to {pd.Timestamp(t1):%Y-%m-%d %H:%M} UTC"


def run_sources(run: Run) -> str:
    a = run.attrs
    return (
        f"Model: {a.get('model', 'SFINCS')}, {a.get('roughness', 'roughness n/a')}, run through "
        f"eWaterCycle ({a.get('plugin', 'plugin n/a')}, image {a.get('model_image', 'n/a')}); "
        f"sea boundary: {a.get('boundary', 'n/a')}. Observations: "
        "Rijkswaterstaat water level gauges, 10-min, m NAP, master dataset "
        f"v{a.get('master_version', '?')} /stations (data/raw/rws_gauges/SOURCE.md)."
    )


SETUP_SFINCS = (
    "Model domain (200 m grid) with bed level (vaklodingen, AHN and EMODnet, m NAP), open "
    "boundary cells, master /boundary forcing points (GTSM mean level, FES tide) and the "
    "validation gauges. Not run-specific."
)
SETUP_DFLOWFM = (
    "D-Flow FM grid (data/model/dflowfm/zeeland_net.nc) coloured by cell bed level (mean of the "
    "node values from vaklodingen, AHN and EMODnet, m NAP), the open boundary (west and north "
    "edges), master /boundary forcing points (GTSM mean level, FES tide), the validation gauges "
    "and the Oosterscheldekering as thin dams with three gate openings (general structures, "
    "OpenStreetMap geometry). Not run-specific."
)


def write_captions(run: Run, out: Path, springneap: tuple, peak: tuple) -> None:
    """captions.md: per figure file its content, run id, period and data sources (spec 9)."""
    head = f"Run {run.label()}, analysis period {_span(run.model.index[0], run.model.index[-1])}"
    head += " (spin-up excluded)."
    entries = []
    for s in run.model.columns:
        name = run.station_name[s]
        entries += [
            (f"timeseries_{s}_springneap.png/.svg", f"Observed and modelled water level at "
             f"{name}, one spring-neap cycle: {_span(*springneap)}."),
            (f"timeseries_{s}_peak.png/.svg", f"Observed and modelled water level at {name}, "
             f"3 days around the highest observed level at Vlissingen: {_span(*peak)}."),
        ]  # fmt: skip
    if run.long_enough_for_constituents:
        entries.append(("constituents.png", "M2, S2 and M4 amplitude and phase per gauge, "
                        "observed vs modelled: hatyan analysis of both series on the same times "
                        "with nodal factors (Greenwich phase lag, UTC)."))  # fmt: skip
        what = "M2 amplitude error (model minus observed, cm) and phase error"
    else:
        what = "water level RMSE (m)"
    entries += [
        ("skill.csv, skill.md", "Per gauge: RMSE, bias, correlation, amplitude ratio, lag and, "
         "for runs of at least a spring-neap cycle, M2/S2/M4 errors (model minus observed)."),
        ("skill_map.png", f"Gauges on the model domain, coloured by {what}."),
        ("setup.png", SETUP_DFLOWFM if is_dflowfm(run) else SETUP_SFINCS),
    ]  # fmt: skip
    text = f"# Figure captions: {run.run_id}\n\n{head}\n\n{run_sources(run)}\n\n"
    text += "".join(f"- **{f}**: {c}\n" for f, c in entries)
    (out / "captions.md").write_text(text)


def make_all(run_id: str, out_root: Path = OUT) -> Path:
    style()
    run = Run(run_id)
    out = out_root / run_id
    out.mkdir(parents=True, exist_ok=True)
    table = skill(run)
    write_skill_table(table, run, out)
    springneap = (run.model.index[0], min(run.model.index[0] + SPRING_NEAP, run.model.index[-1]))
    peak = peak_window(run)
    for s in run.model.columns:
        timeseries(run, s, springneap, "springneap", out)
        timeseries(run, s, peak, "peak", out)
    if run.long_enough_for_constituents:
        constituents(table, run, out)
    skill_map(table, run, out)
    setup(run, out)
    write_captions(run, out, springneap, peak)
    return out


def field_norm(zs_max: float) -> mpl.colors.Normalize:
    """Water level scale from -2.5 m NAP to the field's maximum (at least +2.5), half metres:
    tides keep +-2.5 m, storms (peaks 3.5-4.5 m NAP) are not clipped. Shared with the map."""
    return mpl.colors.Normalize(vmin=-2.5, vmax=max(2.5, float(np.ceil(zs_max * 2) / 2)))


def speed_norm(speed_p99: float) -> mpl.colors.Normalize:
    """Speed scale from 0 to the field's 99th percentile (at least 1.5 m/s), half m/s."""
    return mpl.colors.Normalize(vmin=0.0, vmax=max(1.5, float(np.ceil(speed_p99 * 2) / 2)))


SPEED_CMAP = mpl.colors.LinearSegmentedColormap.from_list(
    "speed", ["#f2f7fd", "#84b9f3", "#338ced", "#1b64be", "#0e3d7e"]
)  # sequential blue (palette reference)
QUIVER_STEP = 12  # cells between velocity arrows (2.4 km on the 200 m grid)
FIELD_MOMENTS = {
    "high_water": "High water",
    "low_water": "Low water",
    "peak_flood": "Peak flood",
    "peak_ebb": "Peak ebb",
}


def field_moments(level: pd.Series) -> dict:
    """Times of high and low water and of the steepest rise (flood) and fall (ebb)."""
    rate = level.diff()
    return {
        "high_water": level.idxmax(),
        "low_water": level.idxmin(),
        "peak_flood": rate.idxmax(),
        "peak_ebb": rate.idxmin(),
    }


def field_maps(run_dir: Path, out_root: Path = OUT, dry_m: float = 0.05) -> dict:
    """Water level (and velocity, when the run wrote it) on the grid at the four moments at
    Vlissingen, after the spin-up."""
    style()
    run_dir = Path(run_dir)
    import json

    prov = json.loads((run_dir / "provenance.json").read_text())
    out = out_root / run_dir.name
    out.mkdir(parents=True, exist_ok=True)
    st = xr.open_dataset(run_dir / "stations.nc")
    with load_map(run_dir) as m:
        t0 = m["time"].values[0] + np.timedelta64(int(prov["spinup_days"] * 86400), "s")
        m = m.sel(time=slice(t0, None))
        i = list(map(str, st["station_id"].values)).index("vlissingen")
        level = st["water_level"].isel(station=i).to_series()
        level = level.reindex(pd.DatetimeIndex(m["time"].values), method="nearest")
        cx, cy = m["corner_x"].values, m["corner_y"].values
        extent = (cx.min(), cx.max(), cy.min(), cy.max())
        written = {}
        moments = field_moments(level)
        snap = m.sel(time=list(moments.values()))
        wet = snap["h"] >= dry_m
        norm = field_norm(float(snap["zs"].where(wet).max()))
        if "u" in snap and "v" in snap:
            spd = np.hypot(snap["u"], snap["v"]).where(wet).values
            snorm = speed_norm(float(np.nanpercentile(spd, 99)))
        for key, t in moments.items():
            frame = m.sel(time=t)
            dry = frame["h"].values < dry_m
            vel = "u" in frame and "v" in frame  # only runs with storevel = 1
            fig, axes = plt.subplots(1, 2 if vel else 1, figsize=(15, 6.4) if vel else (8, 6.8))
            axes = np.atleast_1d(axes)
            x, y = float(st["x_rd"][i]), float(st["y_rd"][i])
            for ax in axes:
                _domain_background(ax)
                ax.scatter([x], [y], s=50, color=SURFACE, edgecolors=INK, zorder=4)
                ax.annotate("Vlissingen", (x, y), xytext=(6, 4), textcoords="offset points",
                            fontsize=7, color=INK)  # fmt: skip
            zs = np.where(dry, np.nan, frame["zs"].values)
            im = axes[0].imshow(
                zs, origin="lower", extent=extent, cmap="viridis", norm=norm,
                interpolation="nearest",
            )  # fmt: skip
            fig.colorbar(im, ax=axes[0], shrink=0.6, label="Water level (m NAP)")
            axes[0].set_title("Water level")
            if vel:
                u = np.where(dry, np.nan, frame["u"].values)
                v = np.where(dry, np.nan, frame["v"].values)
                im = axes[1].imshow(
                    np.hypot(u, v), origin="lower", extent=extent, cmap=SPEED_CMAP,
                    norm=snorm, interpolation="nearest",
                )  # fmt: skip
                fig.colorbar(im, ax=axes[1], shrink=0.6, label="Depth-averaged speed (m/s)")
                k = QUIVER_STEP  # arrows every k cells, direction only (unit length)
                xc = (cx[:-1, :-1] + cx[1:, 1:]) / 2
                yc = (cy[:-1, :-1] + cy[1:, 1:]) / 2
                us, vs = u[::k, ::k], v[::k, ::k]
                sp = np.hypot(us, vs)
                keep = sp > 0.05  # also drops dry (NaN) cells
                us, vs, sp = us[keep], vs[keep], sp[keep]
                axes[1].quiver(
                    xc[::k, ::k][keep], yc[::k, ::k][keep], us / sp, vs / sp,
                    color=INK, scale=45, width=0.0018, headwidth=4, zorder=3,
                )  # fmt: skip
                axes[1].set_title(f"Depth-averaged velocity (arrows: direction, every "
                                  f"{k * 0.2:.1f} km, speed > 0.05 m/s)")  # fmt: skip
            fig.suptitle(
                f"{FIELD_MOMENTS[key]} at Vlissingen, {pd.Timestamp(t):%Y-%m-%d %H:%M} UTC: "
                f"{run_dir.name} {prov.get('label', '')}. Cells with less than "
                f"{dry_m * 100:.0f} cm of water left out (light blue = dry model cells)",
                x=0.01, ha="left", fontsize=10,
            )  # fmt: skip
            name = f"field_{key}.png"
            fig.savefig(out / name)
            plt.close(fig)
            written[key] = {"time": f"{pd.Timestamp(t):%Y-%m-%d %H:%M}", "file": name}
    (out / "fields.json").write_text(json.dumps(written, indent=1) + "\n")
    vel_text = " and depth-averaged velocity (speed in m/s, arrows for direction)" if vel else ""
    (out / "captions.md").write_text(
        f"# Figure captions: {run_dir.name}\n\nRun {run_dir.name} {prov.get('label', '')}, "
        f"model {prov.get('model', 'SFINCS')}, {prov.get('roughness', '')}, sea boundary: "
        f"{prov.get('boundary', 'n/a')}. Fields from the model's map output "
        f"({map_file(run_dir).relative_to(run_dir)} in the run folder; not stored in the "
        "master; D-Flow FM cells sampled onto the 200 m domain grid), after the "
        f"{prov['spinup_days']}-day spin-up. Moments from the run's water level at Vlissingen. "
        f"Cells with less than {dry_m * 100:.0f} cm of water are left out.\n\n"
        + "".join(
            f"- **{v['file']}**: water level (m NAP){vel_text} at "
            f"{FIELD_MOMENTS[k].lower()}, {v['time']} UTC.\n"
            for k, v in written.items()
        )
    )
    return written


def field_gif(
    run_dir: Path, out_root: Path = OUT, every: int = 3, width_px: int = 720, colors: int = 256,
    dry_m: float = 0.05, frame_ms: int = 120,
) -> Path:  # fmt: skip
    """Light animated GIF of the water level of a field run, for sharing outside the dashboard.

    Every `every`-th map frame after the spin-up, `width_px` wide, one shared palette of
    `colors` colours (small file, no flicker). Each frame: water level on the grid (dry cells
    show the domain background) and the Vlissingen water level, model and observed, with a
    cursor at the frame time.
    """
    import io
    import json

    from PIL import Image

    from zeeland.master.io import validation_stations

    style()
    run_dir = Path(run_dir)
    prov = json.loads((run_dir / "provenance.json").read_text())
    out = out_root / run_dir.name
    out.mkdir(parents=True, exist_ok=True)
    st = xr.open_dataset(run_dir / "stations.nc")
    i = list(map(str, st["station_id"].values)).index("vlissingen")
    model = st["water_level"].isel(station=i).to_series()
    with load_map(run_dir) as m:
        t0 = m["time"].values[0] + np.timedelta64(int(prov["spinup_days"] * 86400), "s")
        m = m.sel(time=slice(t0, None)).isel(time=slice(None, None, every))
        cx, cy = m["corner_x"].values, m["corner_y"].values
        extent = (cx.min(), cx.max(), cy.min(), cy.max())
        wet = m["h"] >= dry_m
        norm = field_norm(float(m["zs"].where(wet).max()))
        times = pd.DatetimeIndex(m["time"].values)
        model = model[times[0] : times[-1]]
        obs_all = validation_stations()
        oi = list(map(str, obs_all["station_id"].values)).index("vlissingen")
        obs = obs_all["water_level"].isel(station=oi).sel(time=slice(times[0], times[-1]))
        obs = obs.to_series()
        dpi = 100
        fig = plt.figure(figsize=(width_px / dpi, width_px / dpi * 0.78), dpi=dpi)
        ax = fig.add_axes([0.0, 0.27, 0.84, 0.66])
        cax = fig.add_axes([0.86, 0.33, 0.025, 0.54])
        ts = fig.add_axes([0.09, 0.055, 0.88, 0.16])
        _domain_background(ax)
        im = ax.imshow(np.full(m["zs"].shape[1:], np.nan), origin="lower", extent=extent,
                       cmap="viridis", norm=norm, interpolation="nearest")  # fmt: skip
        with xr.open_dataset(DOMAIN) as d:  # crop to the active cells
            act = d["active"].values.astype(bool)
            ys = d["y"].values[act.any(axis=1)]
            xs = d["x"].values[act.any(axis=0)]
        ax.set_xlim(xs.min() - 1000, xs.max() + 1000)
        ax.set_ylim(ys.min() - 1000, ys.max() + 1000)
        ax.set_axis_off()
        x, y = float(st["x_rd"][i]), float(st["y_rd"][i])
        ax.scatter([x], [y], s=30, color=SURFACE, edgecolors=INK, zorder=3)
        ax.annotate("Vlissingen", (x, y), xytext=(5, 3), textcoords="offset points",
                    fontsize=7, color=INK)  # fmt: skip
        fig.colorbar(im, cax=cax, label="Water level (m NAP)")
        title = fig.suptitle("", x=0.02, ha="left", fontsize=10)
        ts.plot(obs.index, obs, color=OBSERVED, lw=0.9, label="Observed")
        ts.plot(model.index, model, color=SERIES[0], lw=1.1, label="Model")
        ts.set_ylabel("m NAP", fontsize=7)
        ts.tick_params(labelsize=7)
        ts.legend(loc="upper left", ncols=2, fontsize=7)
        ts.set_title("Vlissingen", fontsize=8)
        ts.margins(x=0)
        cursor = ts.axvline(times[0], color=SERIES[1], lw=1.2)
        name = prov.get("event") or prov.get("label", run_dir.name)
        frames = []
        for k, t in enumerate(times):
            zs = m["zs"].isel(time=k).values
            im.set_data(np.where(wet.isel(time=k).values, zs, np.nan))
            cursor.set_xdata([t, t])
            title.set_text(f"{name}: modelled water level, {t:%Y-%m-%d %H:%M} UTC "
                           f"({prov.get('label', '')}, {run_dir.name})")  # fmt: skip
            buf = io.BytesIO()
            fig.savefig(buf, format="png", dpi=dpi, bbox_inches=None)
            frames.append(Image.open(buf).convert("RGB"))
        plt.close(fig)
    # one palette from a sample of frames: smaller file, no colour flicker between frames
    sample = frames[:: max(1, len(frames) // 8)]
    strip = Image.new("RGB", (frames[0].width, frames[0].height * (len(sample) + 1)))
    for j, f in enumerate(sample):
        strip.paste(f, (0, j * f.height))
    # a block of the cursor colour, so the palette keeps it exactly (thin lines can lose it)
    cursor_rgb = tuple(int(255 * c) for c in plt.matplotlib.colors.to_rgb(SERIES[1]))
    strip.paste(cursor_rgb, (0, len(sample) * frames[0].height, frames[0].width, strip.height))
    palette = strip.quantize(colors=colors, method=Image.Quantize.MEDIANCUT)
    gif = [f.quantize(palette=palette, dither=Image.Dither.NONE) for f in frames]
    path = out / f"{name}_water_level.gif"
    gif[0].save(path, save_all=True, append_images=gif[1:], duration=frame_ms, loop=0,
                optimize=True)  # fmt: skip
    caption = (
        f"- **{path.name}**: animated water level (m NAP) on the model grid every "
        f"{every * 10} min, {times[0]:%Y-%m-%d %H:%M} to {times[-1]:%Y-%m-%d %H:%M} UTC, with "
        "the Vlissingen water level (model and observed, cursor at the frame time); "
        f"{colors}-colour GIF, {frame_ms} ms per frame.\n"
    )
    cap = out / "captions.md"
    lines = [ln for ln in (cap.read_text().splitlines(keepends=True) if cap.exists() else [])
             if not ln.startswith(f"- **{path.name}**")]  # fmt: skip
    cap.write_text("".join(lines or [f"# Figure captions: {run_dir.name}\n\n"]) + caption)
    return path


def storm_figures(event: str, out_root: Path = OUT) -> Path:
    """Per gauge: water level (observed, storm run, tide-only twin) and surge (observed vs
    storm minus twin) over the event window after the spin-up."""
    from zeeland.analysis import storms
    from zeeland.master.io import validation_stations

    style()
    pair = storms.event_pairs()[event]
    storm, tide = storms.model_series(pair["storm"]), storms.model_series(pair["tide"])
    obs_all = validation_stations()
    ids = list(map(str, obs_all["station_id"].values))
    names = dict(zip(ids, map(str, obs_all["station_name"].values), strict=True))
    out = out_root / f"storm_{event}"
    out.mkdir(parents=True, exist_ok=True)
    entries = []
    for s in storm.columns:
        series = obs_all["water_level"].isel(station=ids.index(s)).to_series()
        obs = series.reindex(storm.index)
        pred = storms.tidal_prediction(series[str(storm.index[0].year)], storm.index)
        fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(10, 5.6), sharex=True)
        ax1.plot(obs.index, obs, color=OBSERVED, lw=1.0, label="Observed")
        ax1.plot(storm.index, storm[s], color=SERIES[0], lw=1.2,
                 label=f"Storm run ({pair['storm']})")  # fmt: skip
        ax1.plot(tide.index, tide[s], color=SERIES[1], lw=1.0,
                 label=f"Tide only ({pair['tide']})")  # fmt: skip
        ax1.set_ylabel("Water level (m NAP)")
        ax1.legend(loc="upper left", ncols=3)
        ax2.plot(obs.index, obs - pred, color=OBSERVED, lw=1.0, label="Observed surge")
        ax2.plot(storm.index, storm[s] - tide[s], color=SERIES[0], lw=1.2,
                 label="Model surge (storm minus tide only)")  # fmt: skip
        ax2.set_ylabel("Surge (m)")
        ax2.set_xlabel("Time (UTC)")
        ax2.legend(loc="upper left", ncols=2)
        ax2.margins(x=0)
        for ax in (ax1, ax2):  # headroom for the legends
            lo, hi = ax.get_ylim()
            ax.set_ylim(lo, hi + 0.25 * (hi - lo))
        barrier = (
            " (barrier open in the model, closed in reality)"
            if s in storms.BARRIER_GAUGES and not storms.barrier_closes(pair["storm"])
            else ""
        )
        ax1.set_title(f"{names[s]}{barrier}: storm {event}")
        fig.autofmt_xdate()
        for ext in ("png", "svg"):
            fig.savefig(out / f"storm_{s}.{ext}")
        plt.close(fig)
        entries.append(f"- **storm_{s}.png/.svg**: {names[s]}{barrier}: water level (m NAP) and "
                       "surge (m), observed and modelled.\n")  # fmt: skip
    a = open_master()[f"runs/{pair['storm']}"].attrs
    (out / "captions.md").write_text(
        f"# Figure captions: storm {event}\n\nStorm run {pair['storm']} ({a.get('label', '')}) "
        f"and tide-only twin {pair['tide']}, {_span(storm.index[0], storm.index[-1])} "
        f"(spin-up excluded). Model: {a.get('model')}, {a.get('roughness')}; storm run sea "
        f"boundary: {a.get('boundary')}; meteo: {a.get('meteo')}; discharge: "
        f"{a.get('discharge')}. Observations: Rijkswaterstaat gauges, master v"
        f"{a.get('master_version')} /stations. Observed surge = observations minus a hatyan "
        f"tidal prediction (list 'year', nodal factors) from the observations of "
        f"{storm.index[0].year}; model surge = storm run minus tide-only twin.\n\n"
        + "".join(entries)
    )
    return out


def comparison(runs: list[Run], labels: list[str], tables: list[pd.DataFrame]) -> pd.DataFrame:
    """Long table: one row per run and gauge with RMSE, bias, M2/S2 errors and target checks."""
    rows = []
    for run, label, t in zip(runs, labels, tables, strict=True):
        if "M2_amp_err_m" not in t:
            raise ValueError(f"{run.run_id} is too short for constituents (needs 14.77 days)")
        period = f"{run.model.index[0]:%Y-%m-%d} to {run.model.index[-1]:%Y-%m-%d}"
        for s, r in t.iterrows():
            m2_ok = abs(r["M2_amp_err_m"]) <= TARGET_M2_AMP_M
            ph_ok = abs(r["M2_phase_err_deg"]) <= TARGET_M2_PHASE_DEG
            rows.append(
                {
                    "run": label,
                    "run_id": run.run_id,
                    "period": period,
                    "station_id": s,
                    "station": run.station_name[s],
                    "rmse_m": r["rmse_m"],
                    "bias_m": r["bias_m"],
                    "M2_amp_err_m": r["M2_amp_err_m"],
                    "M2_phase_err_deg": r["M2_phase_err_deg"],
                    "S2_amp_err_m": r["S2_amp_err_m"],
                    "S2_phase_err_deg": r["S2_phase_err_deg"],
                    "M2_amp_ok": m2_ok,
                    "M2_phase_ok": ph_ok,
                    "rmse_ok": (r["rmse_m"] <= TARGET_RMSE_M) if s in RMSE_GAUGES else None,
                }
            )
    return pd.DataFrame(rows)


def _signed(v: float) -> str:
    """Rounded with sign, without a '-0'."""
    return f"{round(v) + 0:+d}" if round(v) else "0"


def write_comparison(df: pd.DataFrame, out: Path) -> None:
    df.to_csv(out / "comparison.csv", index=False, float_format="%.4f")
    mark = {True: "yes", False: "no"}
    labels = list(dict.fromkeys(df["run"]))
    wide = None
    for label in labels:
        d = df[df["run"] == label].set_index("station")
        part = pd.DataFrame(
            {
                f"{label}: M2 amp (cm)": (d["M2_amp_err_m"] * 100).map(_signed)
                + d["M2_amp_ok"].map({True: "", False: " ✗"}),
                f"{label}: M2 phase (deg)": d["M2_phase_err_deg"].map(_signed)
                + d["M2_phase_ok"].map({True: "", False: " ✗"}),
                f"{label}: RMSE (m)": d["rmse_m"].map("{:.2f}".format),
            }
        )
        wide = part if wide is None else wide.join(part)
    lines = [
        "# Skill per gauge: " + " vs ".join(labels),
        "",
        "Errors are model minus observed (negative phase: model tide early). ✗ = outside the "
        f"spec targets: M2 amplitude within {TARGET_M2_AMP_M * 100:.0f} cm, M2 phase within "
        f"{TARGET_M2_PHASE_DEG:.0f} deg at every gauge; RMSE below {TARGET_RMSE_M:.2f} m at "
        "Vlissingen and Hansweert. RMSE compares tide-only runs with observed water levels, "
        "which include surge.",
        "",
    ]
    for label in labels:
        d = df[df["run"] == label]
        both = (d["M2_amp_ok"] & d["M2_phase_ok"]).sum()
        rmse = d.dropna(subset=["rmse_ok"])
        lines.append(
            f"- **{label}** ({d['run_id'].iloc[0]}, {d['period'].iloc[0]} UTC): M2 targets met at "
            f"{both} of {len(d)} gauges (amplitude {d['M2_amp_ok'].sum()}, phase "
            f"{d['M2_phase_ok'].sum()}); RMSE target "
            + ", ".join(
                f"{r.station} {r.rmse_m:.2f} m {mark[bool(r.rmse_ok)]}" for r in rmse.itertuples()
            )
        )
    lines += ["", wide.to_markdown(), ""]
    (out / "comparison.md").write_text("\n".join(lines))


def m2_error_plot(df: pd.DataFrame, out: Path) -> None:
    """M2 amplitude and phase error per gauge for each run, with the target bands."""
    labels = list(dict.fromkeys(df["run"]))
    stations = list(dict.fromkeys(df["station"]))
    y = np.arange(len(stations))
    dodge = np.linspace(-0.18, 0.18, len(labels)) if len(labels) > 1 else [0.0]
    fig, axes = plt.subplots(1, 2, figsize=(11, 0.45 * len(stations) + 1.8), sharey=True)
    panels = (
        ("M2_amp_err_m", 100, TARGET_M2_AMP_M * 100, "M2 amplitude error (cm)"),
        ("M2_phase_err_deg", 1, TARGET_M2_PHASE_DEG, "M2 phase error (deg)"),
    )
    for ax, (col, mult, target, title) in zip(axes, panels, strict=True):
        ax.axvspan(-target, target, color=GRID, alpha=0.6, lw=0, zorder=0)
        ax.axvline(0, color=INK_2, lw=0.8, zorder=1)
        for k, (label, color, marker) in enumerate(zip(labels, SERIES, "osD^", strict=False)):
            d = df[df["run"] == label].set_index("station").loc[stations]
            ax.scatter(
                d[col] * mult,
                y + dodge[k],
                s=42,
                color=color,
                marker=marker,
                edgecolors=SURFACE,
                linewidths=1.0,
                label=label,
                zorder=3,
            )
        ax.set_title(title)
        ax.set_xlabel(
            f"Model - observed ({'cm' if mult == 100 else 'deg'}); band = target ±{target:.0f}"
        )
        ax.grid(axis="y", visible=False)
    axes[0].set_yticks(y, stations)
    axes[0].invert_yaxis()
    axes[0].legend(loc="lower left", bbox_to_anchor=(0, 1.08), ncols=len(labels))
    fig.tight_layout()
    for ext in ("png", "svg"):
        fig.savefig(out / f"m2_errors.{ext}")
    plt.close(fig)


def make_comparison(
    run_ids: list[str], labels: list[str] | None = None, out_root: Path = OUT
) -> Path:
    style()
    runs = [Run(r) for r in run_ids]
    labels = labels or [r.label() for r in runs]
    df = comparison(runs, labels, [skill(r) for r in runs])
    out = out_root / ("compare_" + "_vs_".join(run_ids))
    out.mkdir(parents=True, exist_ok=True)
    write_comparison(df, out)
    m2_error_plot(df, out)
    runs_text = "".join(
        f"- {lab}: run {r.label()}, {_span(r.model.index[0], r.model.index[-1])} "
        f"(spin-up excluded). {run_sources(r)}\n"
        for r, lab in zip(runs, labels, strict=True)
    )
    (out / "captions.md").write_text(
        f"# Figure captions: {out.name}\n\n{runs_text}\n"
        "- **m2_errors.png/.svg**: M2 amplitude error (cm) and phase error (deg) per gauge, "
        "model minus observed, per run; grey band = spec section 8 target.\n"
        "- **comparison.csv, comparison.md**: per gauge and run: RMSE, bias, M2 and S2 errors "
        "and the target checks.\n"
    )
    return out


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--run")
    group.add_argument("--compare", nargs="+", metavar="RUN_ID")
    group.add_argument("--fields", type=Path, metavar="RUN_DIR")
    group.add_argument("--storm", metavar="EVENT", help="e.g. pia_2023 (event in the master)")
    group.add_argument("--gif", type=Path, metavar="RUN_DIR", help="light GIF of a field run")
    parser.add_argument("--labels", nargs="+", help="names for --compare runs, same order")
    args = parser.parse_args()
    if args.compare:
        print(f"wrote {make_comparison(args.compare, args.labels)}")
    elif args.gif:
        print(f"wrote {field_gif(args.gif)}")
    elif args.storm:
        print(f"wrote {storm_figures(args.storm)}")
    elif args.fields:
        field_maps(args.fields)
        print(f"wrote {OUT / args.fields.name}")
    else:
        print(f"wrote {make_all(args.run)}")


if __name__ == "__main__":
    main()
