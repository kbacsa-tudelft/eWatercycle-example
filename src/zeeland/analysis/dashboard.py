"""Static HTML dashboard of every run in the master dataset (spec section 9).

Usage: python -m zeeland.analysis.dashboard [--single-file] [--regenerate]

Writes reports/dashboard/index.html with dashboard_data.js (all numbers, precomputed here; the
browser only displays), the Leaflet map (map.html, see webmap.py) and a vendored copy of
plotly.js (basic bundle 2.35.2, MIT), so it opens from disk without a server or network.
Figures are reused from reports/figures/<run_id>/ and made there first when missing;
--regenerate remakes all of them first (every run, every comparison, the field maps).
--single-file also writes dashboard_single.html with scripts, data and figures inlined, for
sharing; the Leaflet map stays a separate page.

Pages: Overview, Model setup, Data (input figures), Stations, Tidal constituents, Skill, Fields,
Provenance.
Field runs are the latest run folders per label under runs/ from `field_*` campaigns (frequent
map output, not stored in the master): the tidal day and one per storm. The dashboard never
writes to the master dataset.
"""

import argparse
import base64
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path

import jinja2
import numpy as np
import pandas as pd
import xarray as xr
from markdown_it import MarkdownIt

from zeeland.analysis import inputs as input_figures
from zeeland.analysis import storms as storm_skill
from zeeland.analysis import webmap
from zeeland.analysis.fields import map_file
from zeeland.analysis.figures import (
    RMSE_GAUGES,
    TARGET_M2_AMP_M,
    TARGET_M2_PHASE_DEG,
    TARGET_RMSE_M,
    Run,
    dflowfm_mesh,
    field_maps,
    make_all,
    make_comparison,
    storm_figures,
)
from zeeland.ingest.common import REPO_ROOT
from zeeland.master.io import open_master

OUT = REPO_ROOT / "reports" / "dashboard"
FIG = REPO_ROOT / "reports" / "figures"
RUNS = REPO_ROOT / "runs"
ASSETS = Path(__file__).with_name("assets")
PLOTLY = ASSETS / "plotly-basic-2.35.2"
DECISIONS = REPO_ROOT / "reports" / "decision_log.md"
EXTRA_FIGURES = {  # project-level figures shown on the Skill page when present
    "Calibration sweep: uniform Manning": FIG / "phase5" / "calibration_uniform_manning.png",
}
HOURLY_BEYOND = pd.Timedelta(days=30)  # spec: downsample long series for display


def _clean(v):
    """JSON-safe number: NaN to None, numpy scalars to Python."""
    if isinstance(v, (float, np.floating)):
        return None if not np.isfinite(v) else round(float(v), 4)
    if isinstance(v, (np.integer, np.bool_)):
        return v.item()
    return v


def _rel(path: Path) -> str:
    return str(Path("..") / path.relative_to(REPO_ROOT / "reports"))


def run_skill(run_id: str) -> dict:
    """Per station skill from reports/figures/<run_id>/skill.csv, with spec target flags."""
    if not (FIG / run_id / "skill.csv").exists():
        make_all(run_id)
    table = pd.read_csv(FIG / run_id / "skill.csv", index_col="station_id")
    out = {}
    for s, row in table.iterrows():
        r = {k: _clean(v) for k, v in row.items()}
        if r.get("M2_amp_err_m") is not None:
            r["M2_amp_ok"] = abs(r["M2_amp_err_m"]) <= TARGET_M2_AMP_M
            r["M2_phase_ok"] = abs(r["M2_phase_err_deg"]) <= TARGET_M2_PHASE_DEG
        r["rmse_ok"] = r["rmse_m"] < TARGET_RMSE_M if s in RMSE_GAUGES else None
        out[str(s)] = r
    return out


def headline(skill: dict) -> dict:
    """One line of skill per run for the Overview table."""
    rows = list(skill.values())
    h = {f"rmse_{g}_m": skill.get(g, {}).get("rmse_m") for g in RMSE_GAUGES}
    if rows and rows[0].get("M2_amp_err_m") is not None:
        h["m2_ok"] = sum(r["M2_amp_ok"] and r["M2_phase_ok"] for r in rows)
        h["m2_amp_med_abs_cm"] = _clean(np.median([abs(r["M2_amp_err_m"]) for r in rows]) * 100)
        h["m2_phase_med_abs_deg"] = _clean(np.median([abs(r["M2_phase_err_deg"]) for r in rows]))
    h["n_stations"] = len(rows)
    return h


def series(run: Run) -> tuple[dict, dict]:
    """Model and observed series for display: 10-min, or hourly beyond 30 days."""
    model, obs = run.model, run.obs.reindex(run.model.index)
    if model.index[-1] - model.index[0] > HOURLY_BEYOND:
        keep = model.index.minute == 0
        model, obs = model[keep], obs[keep]
    step = int((model.index[1] - model.index[0]) / pd.Timedelta("1min"))
    head = {"t0": f"{model.index[0]:%Y-%m-%dT%H:%M}Z", "step_min": step}

    def cols(df):
        return {s: [_clean(v) for v in df[s].round(3).to_numpy()] for s in df.columns}

    return head | {"values": cols(model)}, head | {"values": cols(obs)}


def runs_data(run_ids: list[str]) -> tuple[list, dict, dict]:
    tree = open_master()
    runs, model_series, obs_series = [], {}, {}
    for run_id in run_ids:
        attrs = {k: _clean(v) for k, v in tree[f"runs/{run_id}"].attrs.items()}
        run = Run(run_id)
        skill = run_skill(run_id)
        campaign = attrs.get("campaign") or "test"
        period = f"{run.model.index[0]:%Y-%m-%d} to {run.model.index[-1]:%Y-%m-%d}"
        m, o = series(run)
        model_series[run_id] = m
        obs_series.setdefault(period, o)
        figs = {
            f.stem: _rel(f)
            for f in sorted((FIG / run_id).glob("*.png"))
            if not f.stem.startswith("timeseries_")
        }
        runs.append(
            {
                "run_id": run_id,
                "type": campaign.split("_")[0],
                "campaign": campaign,
                "label": attrs.get("label") or "",
                "period": period,
                "master_version": attrs.get("master_version"),
                "roughness": attrs.get("roughness"),
                "host": attrs.get("host"),
                "skill": skill,
                "headline": headline(skill),
                "figures": figs,
                "figure_dir": _rel(FIG / run_id),
                "provenance": attrs,
            }
        )
    return runs, model_series, obs_series


def setup_data(default_run: str | None) -> dict:
    """Setup figure and grid statistics (rows of label, value) of the default run's model."""
    model = ""
    if default_run:
        model = str(open_master()[f"runs/{default_run}"].attrs.get("model", ""))
    if model.startswith("D-Flow FM"):
        mesh = dflowfm_mesh()
        size, bed = mesh["size"], mesh["bed"]
        grid = [
            ["Model", "D-Flow FM (unstructured)"],
            ["Cells", f"{len(size):,}"],
            ["Cell size (√area)", f"{size.min():.0f} to {size.max():.0f} m"],
            ["Bed level range", f"{bed.min():.1f} to {bed.max():.1f} m NAP"],
            ["Oosterscheldekering", "thin dams + 3 gate openings (general structures)"],
        ]
    else:
        with xr.open_dataset(webmap.DOMAIN) as d:
            active, res = d["active"].values == 1, float(d.attrs["resolution_m"])
            bed = d["bed_level"].values[active]
            nx, ny = d.sizes["x"], d.sizes["y"]
            grid = [
                ["Model", "SFINCS (regular grid)"],
                ["Active cells", f"{int(active.sum()):,}"],
                ["Resolution", f"{res:.0f} m (uniform)"],
                ["Grid", f"{nx} × {ny} cells, {nx * res / 1000:.1f} × {ny * res / 1000:.1f} km"],
                ["Open boundary cells", str(int((d["boundary"].values == 1).sum()))],
                ["Bed level range", f"{np.nanmin(bed):.1f} to {np.nanmax(bed):.1f} m NAP"],
            ]
    fig = FIG / default_run / "setup.png" if default_run else None
    return {
        "figure": _rel(fig) if fig and fig.exists() else None,
        "grid": grid,
        "boundary": webmap.boundary_points(),
    }


def has_map(run_dir: Path) -> bool:
    try:
        return map_file(run_dir).exists()
    except FileNotFoundError:
        return False


def field_runs() -> list[Path]:
    """Finished runs of field_* campaigns that still have their map output, the latest per
    event (the tidal day counts as one), so a newer model's field run replaces the older one:
    tide-only first, then storms by date (from the run's forcing window)."""
    latest: dict[str, Path] = {}
    for prov_file in sorted(RUNS.glob("run_*/provenance.json")):
        prov = json.loads(prov_file.read_text())
        status = prov_file.with_name("status").read_text().strip()
        if (
            prov.get("campaign", "").startswith("field")
            and status in ("done", "stored")
            and has_map(prov_file.parent)
        ):
            latest[prov.get("event") or "tide"] = prov_file.parent  # sorted: latest wins

    def order(run_dir: Path):
        prov = json.loads((run_dir / "provenance.json").read_text())
        return (bool(prov.get("event")), prov.get("forcing_window", ""))

    return sorted(latest.values(), key=order)


def fields_data(run_dir: Path) -> dict:
    meta = FIG / run_dir.name / "fields.json"
    moments = json.loads(meta.read_text()) if meta.exists() else field_maps(run_dir)
    prov = json.loads((run_dir / "provenance.json").read_text())
    return {
        "run_id": run_dir.name,
        "label": prov.get("label", ""),
        "event": prov.get("event", ""),
        "snapshots": [
            {"key": k, "time": v["time"], "image": _rel(FIG / run_dir.name / v["file"])}
            for k, v in moments.items()
        ],
    }


def storms_data() -> list:
    """Storm skill table rows and per-gauge figures for each event (made when missing)."""
    events = storm_skill.event_pairs()
    if not events:
        return []
    csv = storm_skill.OUT / "storm_skill.csv"
    table = pd.read_csv(csv) if csv.exists() else storm_skill.write_tables().reset_index()
    if set(table["event"]) != set(events):
        table = storm_skill.write_tables().reset_index()
    out = []
    for event, pair in events.items():
        d = FIG / f"storm_{event}"
        if not (d / "captions.md").exists():
            storm_figures(event)
        rows = table[table["event"] == event]
        out.append(
            {
                "event": event,
                "storm_run": pair["storm"],
                "tide_run": pair["tide"],
                "rows": [{k: _clean(v) for k, v in r.items()} for r in rows.to_dict("records")],
                "figures": {
                    r["station_id"]: _rel(d / f"storm_{r['station_id']}.png")
                    for r in rows.to_dict("records")
                },
            }
        )
    return out


def inputs_data() -> list:
    """Input data figures with titles and captions (made when missing)."""
    meta = input_figures.FIG / "inputs.json"
    items = json.loads(meta.read_text()) if meta.exists() else input_figures.make_all()
    return [{**m, "image": _rel(input_figures.FIG / m["file"])} for m in items]


def comparisons() -> list:
    out = []
    for d in sorted(FIG.glob("compare_*")):
        md = d / "comparison.md"
        title = md.read_text().splitlines()[0].lstrip("# ") if md.exists() else d.name
        out.append({"title": title, "image": _rel(d / "m2_errors.png"), "dir": _rel(d)})
    return out


def stations() -> list:
    st = open_master()["stations"].to_dataset()
    return [
        {"id": str(s), "name": str(n), "lat": float(la), "lon": float(lo)}
        for s, n, la, lo in zip(
            st["station_id"].values,
            st["station_name"].values,
            st["lat"].values,
            st["lon"].values,
            strict=True,
        )
    ]


def default_selection(run_ids: list[str]) -> list[str]:
    """Runs of the latest comparison, else the latest run."""
    for d in sorted(FIG.glob("compare_*"), reverse=True):
        ids = d.name.removeprefix("compare_").split("_vs_")
        if all(i in run_ids for i in ids):
            return ids[:4]
    return run_ids[-1:]


def _data_uri(png: Path) -> str:
    return "data:image/png;base64," + base64.b64encode(png.read_bytes()).decode()


def _inline_images(obj, base: Path):
    """Replace relative figure paths with data URIs (single-file export)."""
    if isinstance(obj, dict):
        return {k: _inline_images(v, base) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_inline_images(v, base) for v in obj]
    if isinstance(obj, str) and obj.endswith(".png") and (base / obj).exists():
        return _data_uri(base / obj)
    return obj


def regenerate(run_ids: list[str]) -> None:
    """Remake every figure from the master and the run folders (spec section 9 acceptance)."""
    for run_id in run_ids:
        make_all(run_id)
    for d in sorted(FIG.glob("compare_*")):
        ids = d.name.removeprefix("compare_").split("_vs_")
        if all(i in run_ids for i in ids):
            labels = pd.read_csv(d / "comparison.csv")["run"].drop_duplicates().tolist()
            make_comparison(ids, labels if len(labels) == len(ids) else None)
    for frun in field_runs():
        field_maps(frun)
    storm_skill.write_tables()
    for event in storm_skill.event_pairs():
        storm_figures(event)
    input_figures.make_all()


def build(out: Path = OUT, single_file: bool = False, regen: bool = False) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    run_ids = sorted(open_master()["runs"].children)
    if regen:
        regenerate(run_ids)
    selection = default_selection(run_ids)
    runs, model_series, obs_series = runs_data(run_ids)
    fruns = field_runs()
    # map.html: gauge skill (default: the dashboard's selected run), layers, animations
    webmap.build(run_ids, out, fields=fruns, default_run=selection[-1] if selection else None)
    data = {
        "version": open_master().attrs["version"],
        "built": datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC"),
        "targets": {
            "m2_amp_m": TARGET_M2_AMP_M,
            "m2_phase_deg": TARGET_M2_PHASE_DEG,
            "rmse_m": TARGET_RMSE_M,
            "rmse_gauges": list(RMSE_GAUGES),
        },
        "stations": stations(),
        "runs": runs,
        "selection": selection,
        "model_series": model_series,
        "obs_series": obs_series,
        "setup": setup_data(selection[-1] if selection else None),
        "comparisons": comparisons(),
        "storms": storms_data(),
        "inputs": inputs_data(),
        "extra_figures": [
            {"title": t, "image": _rel(p)} for t, p in EXTRA_FIGURES.items() if p.exists()
        ],  # fmt: skip
        "fields": [fields_data(f) for f in fruns],
        "domain": {
            "image": _data_uri(out / "layers" / "domain.png"),  # small; Plotly loads it reliably
            "bounds": json.loads(
                (out / "map_data.js").read_text().removeprefix("window.MAPDATA = ").rstrip(";\n")
            )["rasters"]["domain"]["bounds"],
        },
        "decision_log": MarkdownIt("commonmark").enable("table").render(DECISIONS.read_text()),
    }
    env = jinja2.Environment(loader=jinja2.FileSystemLoader(ASSETS), autoescape=True)
    page = env.get_template("dashboard.html")
    shutil.copytree(PLOTLY, out / "vendor" / PLOTLY.name, dirs_exist_ok=True)
    js = "window.DASH = " + json.dumps(data) + ";\n"
    (out / "dashboard_data.js").write_text(js)
    (out / "index.html").write_text(page.render(single=False, plotly_dir=PLOTLY.name))
    if single_file:
        inline = "window.DASH = " + json.dumps(_inline_images(data, out)) + ";\n"
        html = page.render(
            single=True,
            plotly=(PLOTLY / "plotly-basic.min.js").read_text().replace("</script", "<\\/script"),
            data=inline.replace("</", "<\\/"),
        )
        (out / "dashboard_single.html").write_text(html)
    return out / "index.html"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--single-file", action="store_true", help="also write a one-file copy")
    parser.add_argument("--regenerate", action="store_true", help="remake every figure first")
    args = parser.parse_args()
    print(f"wrote {build(single_file=args.single_file, regen=args.regenerate)}")


if __name__ == "__main__":
    main()
