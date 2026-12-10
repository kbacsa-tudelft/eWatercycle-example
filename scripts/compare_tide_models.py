"""Compare stored runs on one common window: M2/S2 errors per gauge and the M2 cost.

Usage: python scripts/compare_tide_models.py --start 2019-03-01 --end 2019-03-18 \
           --runs run_20261202_003 run_A run_B --out reports/figures/phase5/fes2022_trial

Both model and observations are cut to [start, end) (after every run's spin-up) and analysed
with hatyan using the same settings (constituent list for the window length). Writes <out>.md
and <out>.json.
"""

import argparse
import json
from pathlib import Path

import pandas as pd

from zeeland.analysis.harmonics import constituent_errors, m2_cost
from zeeland.analysis.storms import model_series
from zeeland.master.io import open_master, validation_stations


def errors(run_id: str, start: str, end: str) -> dict:
    model = model_series(run_id)[start:end]
    model = model[model.index < pd.Timestamp(end)]
    obs = validation_stations()
    ids = list(map(str, obs["station_id"].values))
    out = {}
    for s in model.columns:
        o = obs["water_level"].isel(station=ids.index(s)).to_series()
        out[s] = constituent_errors(model[s], o[model.index[0] : model.index[-1]])
    return out


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start", required=True)
    p.add_argument("--end", required=True)
    p.add_argument("--runs", nargs="+", required=True)
    p.add_argument("--out", type=Path, required=True)
    a = p.parse_args()
    runs = open_master()["runs"]
    names = dict(
        zip(
            map(str, validation_stations()["station_id"].values),
            map(str, validation_stations()["station_name"].values),
            strict=True,
        )
    )
    result, rows = {}, []
    for r in a.runs:
        attrs = runs[r].attrs
        e = errors(r, a.start, a.end)
        boundary = str(attrs.get("boundary", ""))
        tide = "FES2022" if "FES2022" in boundary else "FES2014"
        result[r] = {
            "label": attrs.get("label", ""),
            "tide_model": tide,
            "roughness": attrs.get("roughness", ""),
            "m2_cost_m": m2_cost(e),
            "errors": e,
        }
        for s, v in e.items():
            rows.append(
                {
                    "run": f"{r} ({tide}, {attrs.get('roughness', '').split()[-2]})",
                    "gauge": names[s],
                    "M2 amp err (cm)": v["M2"]["amp_err_m"] * 100,
                    "M2 phase err (deg)": v["M2"]["phase_err_deg"],
                    "S2 amp err (cm)": v["S2"]["amp_err_m"] * 100,
                    "S2 phase err (deg)": v["S2"]["phase_err_deg"],
                }
            )
    df = pd.DataFrame(rows)
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.with_suffix(".json").write_text(json.dumps(result, indent=1) + "\n")
    wide = df.pivot(index="gauge", columns="run", values="M2 amp err (cm)").round(0)
    phase = df.pivot(index="gauge", columns="run", values="M2 phase err (deg)").round(0)
    lines = [
        f"# Tide model comparison, {a.start} to {a.end} (after spin-up)",
        "",
        "Model minus observed; hatyan, same settings for all runs on the same window.",
        "",
        "| Run | Tide model | Roughness | M2 cost (m) | M2 targets met (10 cm, 10 deg) |",
        "| --- | --- | --- | --- | --- |",
    ]
    for r, v in result.items():
        met = sum(
            abs(x["M2"]["amp_err_m"]) <= 0.10 and abs(x["M2"]["phase_err_deg"]) <= 10
            for x in v["errors"].values()
        )
        lines.append(
            f"| {r} | {v['tide_model']} | {v['roughness']} | {v['m2_cost_m']:.3f} | "
            f"{met} of {len(v['errors'])} |"
        )
    lines += ["", "## M2 amplitude error (cm)", "", wide.to_markdown(), ""]
    lines += ["## M2 phase error (deg)", "", phase.to_markdown(), ""]
    a.out.with_suffix(".md").write_text("\n".join(lines))
    print("\n".join(lines[:12]))


if __name__ == "__main__":
    main()
