"""Storm skill per event and gauge (spec section 8, surge runs), from the master only.

Usage: python -m zeeland.analysis.storms
Writes reports/figures/phase5/storm_skill.csv and storm_skill.md.

Each event has a storm run (tide_surge boundary, ERA5 wind and pressure) and a tide-only twin
on the same window (provenance attribute `event`; the storm run has `meteo` other than
"none"). After the spin-up, per gauge:
- peak water level, observed and modelled (storm run), its error and timing error; the model
  peak is searched within 12 h of the observed peak;
- surge: model = storm run minus twin; observed = observations minus a hatyan tidal
  prediction (constituent list "year", nodal factors) from the observations of the calendar
  year, so both leave out the tide and the year's mean level;
- RMSE of the storm run and of the twin against the observed water level.
Gauges behind or at the Oosterscheldekering are flagged when the barrier stays open in the
model (SFINCS, or D-Flow FM without closure control): it was closed during all three events
(decision log). D-Flow FM storm runs with closure control are judged there too, except for the
surge at Stavenisse: the twin closes at the same time but reopens on its own levels.
"""

import argparse

import hatyan
import numpy as np
import pandas as pd

from zeeland.analysis.validation import compare
from zeeland.ingest.common import REPO_ROOT
from zeeland.master.io import open_master, validation_stations
from zeeland.model.tide import SETTINGS

OUT = REPO_ROOT / "reports" / "figures" / "phase5"
BARRIER_GAUGES = ("oosterschelde.roompotsluis.buiten", "stavenisse")
PEAK_SEARCH = pd.Timedelta("12h")
INSIDE_NOTE = (
    "Barrier closed in both runs: the twin reopens on its own levels, at a different time from "
    "the storm run, so the surge columns at Stavenisse (inside) are not valid; its peak and RMSE "
    "are (decision log 2026-12-23)."
)


def event_pairs() -> dict[str, dict[str, str]]:
    """{event: {"storm": run_id, "tide": run_id}} from the run provenance in the master."""
    runs = open_master()["runs"]
    pairs: dict[str, dict[str, str]] = {}
    for run_id in sorted(runs.children):
        a = runs[run_id].attrs
        if a.get("event"):
            kind = "storm" if a.get("meteo", "none") != "none" else "tide"
            pairs.setdefault(a["event"], {})[kind] = run_id
    return {e: p for e, p in pairs.items() if {"storm", "tide"} <= p.keys()}


def model_series(run_id: str) -> pd.DataFrame:
    """Modelled water level (time x station) after the run's spin-up."""
    ds = open_master()[f"runs/{run_id}"].to_dataset()
    df = ds["water_level"].transpose("time", "station").to_pandas()
    df.columns = [str(s) for s in ds["station_id"].values]
    start = df.index[0] + pd.Timedelta(days=float(ds.attrs["spinup_days"]))
    return df[df.index >= start]


def tidal_prediction(obs_year: pd.Series, times: pd.DatetimeIndex) -> pd.Series:
    """hatyan prediction on `times` from a year of observations (hourly values used)."""
    hourly = obs_year[obs_year.index.minute == 0].dropna()
    ts = pd.DataFrame({"values": hourly.to_numpy()}, index=hourly.index.tz_localize("UTC"))
    comp = hatyan.analysis(ts, "year", **SETTINGS)
    pred = hatyan.prediction(comp, times=times.tz_localize("UTC"))["values"].to_numpy()
    return pd.Series(pred, index=times)


def peak(obs: pd.Series, model: pd.Series) -> dict:
    """Observed peak and the model peak within PEAK_SEARCH of it."""
    t_obs = obs.idxmax()
    near = model[t_obs - PEAK_SEARCH : t_obs + PEAK_SEARCH]
    t_mod = near.idxmax()
    return {
        "peak_obs_m": float(obs.max()),
        "peak_model_m": float(near.max()),
        "peak_err_m": float(near.max() - obs.max()),
        "peak_time_obs": f"{t_obs:%Y-%m-%d %H:%M}",
        "peak_time_err_min": float((t_mod - t_obs) / pd.Timedelta("1min")),
    }


def barrier_closes(run_id: str) -> bool:
    """True when the run closed the Oosterscheldekering (D-Flow FM with closure control)."""
    return "closure control" in str(open_master()[f"runs/{run_id}"].attrs.get("barrier", ""))


def event_skill(storm_id: str, tide_id: str) -> pd.DataFrame:
    storm, tide = model_series(storm_id), model_series(tide_id)
    flag_barrier = not barrier_closes(storm_id)
    obs_all = validation_stations()
    ids = list(map(str, obs_all["station_id"].values))
    names = dict(zip(ids, map(str, obs_all["station_name"].values), strict=True))
    year = storm.index[0].year
    rows = {}
    for s in storm.columns:
        series = obs_all["water_level"].isel(station=ids.index(s)).to_series()
        obs = series.reindex(storm.index)
        pred = tidal_prediction(series[str(year)], storm.index)
        obs_surge, model_surge = obs - pred, storm[s] - tide[s]
        r = {"station": names[s], **peak(obs.dropna(), storm[s])}
        r["surge_peak_obs_m"] = float(obs_surge.max())
        r["surge_peak_model_m"] = float(model_surge.max())
        r["surge_rmse_m"] = compare(model_surge, obs_surge)["rmse_m"]
        r["rmse_storm_run_m"] = compare(storm[s], obs)["rmse_m"]
        r["rmse_tide_run_m"] = compare(tide[s], obs)["rmse_m"]
        r["barrier_affected"] = flag_barrier and s in BARRIER_GAUGES
        rows[s] = r
    return pd.DataFrame.from_dict(rows, orient="index").rename_axis("station_id")


def write_tables(out=OUT) -> pd.DataFrame:
    tables = []
    for event, p in event_pairs().items():
        t = event_skill(p["storm"], p["tide"])
        t.insert(0, "event", event)
        t.insert(1, "storm_run", p["storm"])
        t.insert(2, "tide_run", p["tide"])
        tables.append(t)
    df = pd.concat(tables)
    out.mkdir(parents=True, exist_ok=True)
    df.to_csv(out / "storm_skill.csv", float_format="%.3f")
    lines = [
        "# Storm skill per event and gauge",
        "",
        "Storm run: tide_surge boundary + ERA5 wind and pressure; twin: tide only (same window). "
        "Peak and RMSE against observed water level (m NAP); surge: storm minus twin vs "
        "observations minus a hatyan tidal prediction of the year. Timing: model minus observed "
        "peak time (positive = model late). * = gauge at or behind the Oosterscheldekering, "
        "open in the model (no closure control) but closed during the event: not judged.",
        "",
    ]
    for event, t in df.groupby("event", sort=False):
        lines += [f"## {event} ({t['storm_run'].iloc[0]} vs {t['tide_run'].iloc[0]})", ""]
        if barrier_closes(t["storm_run"].iloc[0]):
            lines += [INSIDE_NOTE, ""]
        md = pd.DataFrame(
            {
                "Gauge": t["station"] + np.where(t["barrier_affected"], " *", ""),
                "Peak obs (m)": t["peak_obs_m"],
                "Peak model (m)": t["peak_model_m"],
                "Peak error (m)": t["peak_err_m"],
                "Timing (min)": t["peak_time_err_min"],
                "Surge peak obs (m)": t["surge_peak_obs_m"],
                "Surge peak model (m)": t["surge_peak_model_m"],
                "Surge RMSE (m)": t["surge_rmse_m"],
                "RMSE storm run (m)": t["rmse_storm_run_m"],
                "RMSE tide run (m)": t["rmse_tide_run_m"],
            }
        )
        lines += [md.to_markdown(index=False, floatfmt=".2f"), ""]
    (out / "storm_skill.md").write_text("\n".join(lines))
    return df


def main() -> None:
    argparse.ArgumentParser(description=__doc__).parse_args()
    df = write_tables()
    print(f"wrote {OUT / 'storm_skill.md'} ({df['event'].nunique()} events)")


if __name__ == "__main__":
    main()
