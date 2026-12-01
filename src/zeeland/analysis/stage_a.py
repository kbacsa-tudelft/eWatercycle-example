"""Phase 4 Stage A check: standalone model water levels vs the validation gauges.

Usage: python -m zeeland.analysis.stage_a --his runs/sfincs_stageA/sfincs_his.nc --spinup-days 1
Writes reports/figures/phase4/stage_a_timeseries.png and stage_a_stats.json.
"""

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import pandas as pd
import xarray as xr

from zeeland.analysis.validation import compare
from zeeland.ingest.common import REPO_ROOT
from zeeland.master.io import validation_stations

OUT = REPO_ROOT / "reports" / "figures" / "phase4"


def stats(his: Path, spinup_days: float) -> tuple[dict, pd.DataFrame, pd.DataFrame]:
    with xr.open_dataset(his) as ds:
        zs = ds["point_zs"].load()
        names = [n.decode().strip() for n in ds["station_name"].values]
    model = pd.DataFrame(zs.values, index=zs["time"].values, columns=names)
    t0 = model.index[0] + pd.Timedelta(days=spinup_days)
    model = model[model.index >= t0]
    st = validation_stations()
    obs = st["water_level"].sel(time=slice(model.index[0], model.index[-1]))
    obs = pd.DataFrame(obs.values.T, index=obs["time"].values, columns=st["station_id"].values)
    result = {n: compare(model[n], obs[n]) for n in names}
    return result, model, obs


def plot(model: pd.DataFrame, obs: pd.DataFrame, result: dict, path: Path) -> None:
    fig, axes = plt.subplots(len(model.columns), 1, figsize=(11, 2.0 * len(model.columns)),
                             sharex=True)  # fmt: skip
    for ax, name in zip(axes, model.columns, strict=True):
        ax.plot(obs.index, obs[name], color="0.2", lw=1.0, label="observed")
        ax.plot(model.index, model[name], color="tab:blue", lw=1.0, label="SFINCS")
        r = result[name]
        ax.set_title(
            f"{name}: amplitude ratio {r['amplitude_ratio']:.2f}, RMSE {r['rmse_m']:.2f} m, "
            f"lag {r['lag_min']:+.0f} min",
            fontsize=9,
            loc="left",
        )
        ax.set_ylabel("m NAP")
    axes[0].legend(loc="upper right", fontsize=8, ncols=2)
    fig.tight_layout()
    fig.savefig(path, dpi=110)
    plt.close(fig)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--his", type=Path, required=True)
    parser.add_argument("--spinup-days", type=float, default=1.0)
    args = parser.parse_args()
    result, model, obs = stats(args.his, args.spinup_days)
    OUT.mkdir(parents=True, exist_ok=True)
    plot(model, obs, result, OUT / "stage_a_timeseries.png")
    window = f"{model.index[0]} to {model.index[-1]} UTC"
    (OUT / "stage_a_stats.json").write_text(
        json.dumps({"window": window, "stations": result}, indent=1) + "\n"
    )
    for name, r in result.items():
        print(f"{name:36s} ratio {r['amplitude_ratio']:.2f}  rmse {r['rmse_m']:.2f}  "
              f"bias {r['bias_m']:+.2f}  lag {r['lag_min']:+.0f} min")  # fmt: skip


if __name__ == "__main__":
    main()
