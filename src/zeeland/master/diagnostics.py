"""Diagnostic plots of the master dataset: one week per station and per boundary point.

Usage: python -m zeeland.master.diagnostics [--start 2019-03-01]
Writes reports/figures/phase2/{stations,boundary}_week.png. Display only.
"""

import argparse
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
import xarray as xr  # noqa: E402

from zeeland.ingest.common import REPO_ROOT  # noqa: E402
from zeeland.master.io import open_master  # noqa: E402
from zeeland.master.qc import FLAGS  # noqa: E402

FIG_DIR = REPO_ROOT / "reports" / "figures" / "phase2"
FLAG_COLORS = {"suspect": "#E69F00", "bad": "#D55E00", "interpolated": "#009E73"}


def week(ds: xr.Dataset, start: str) -> xr.Dataset:
    end = pd.Timestamp(start) + pd.Timedelta("7D")
    return ds.sel(time=slice(start, end - pd.Timedelta("1min")))


def plot_series(ds: xr.Dataset, dim: str, labels: list[str], title: str) -> plt.Figure:
    """One panel per series; flagged values marked by flag colour, NaN shows as a gap."""
    n = ds.sizes[dim]
    fig, axes = plt.subplots(n, 1, figsize=(10, 1.6 * n + 0.8), sharex=True, layout="constrained")
    for ax, i, label in zip(np.atleast_1d(axes), range(n), labels, strict=True):
        s = ds.isel({dim: i})
        t, wl, qc = s["time"].values, s["water_level"].values, s["water_level_qc"].values
        ax.plot(t, wl, lw=0.8, color="#0072B2")
        for name, color in FLAG_COLORS.items():
            m = qc == FLAGS[name]
            if m.any():
                ax.plot(t[m], wl[m], ".", ms=2, color=color, label=name)
        ax.set_ylabel("m NAP")
        ax.set_title(label, loc="left", fontsize=9)
        ax.grid(alpha=0.3)
        if ax.get_legend_handles_labels()[0]:
            ax.legend(loc="upper right", fontsize=7, markerscale=4)
    np.atleast_1d(axes)[-1].set_xlabel("Time [UTC]")
    fig.suptitle(title)
    return fig


def figures(start: str = "2019-03-01", out: Path = FIG_DIR) -> list[Path]:
    tree = open_master()
    out.mkdir(parents=True, exist_ok=True)
    st = week(tree["stations"].to_dataset(), start)
    bnd = week(tree["boundary"].to_dataset(), start)
    figs = {
        "stations_week.png": plot_series(
            st,
            "station",
            [f"{i} ({r})" for i, r in zip(st["station_id"].values, st["role"].values, strict=True)],
            f"Stations, water level, week from {start}",
        ),
        "boundary_week.png": plot_series(
            bnd,
            "bnd_point",
            [
                f"point {p}: {x:.2f} E, {y:.2f} N"
                for p, x, y in zip(
                    bnd["bnd_point"].values, bnd["lon"].values, bnd["lat"].values, strict=True
                )
            ],
            f"Boundary (GTSM + NAP offset), week from {start}",
        ),
    }
    paths = []
    for name, fig in figs.items():
        fig.savefig(out / name, dpi=110)
        plt.close(fig)
        paths.append(out / name)
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default="2019-03-01")
    for p in figures(parser.parse_args().start):
        print(p)


if __name__ == "__main__":
    main()
