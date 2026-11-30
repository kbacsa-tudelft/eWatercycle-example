"""Scheldt discharge (daily mean) from the Flemish HIC KiWIS service (waterinfo.be).

Two series, both kept as delivered (m3 s-1, timestamps with source UTC offset, quality code):
- Melle tij/Zeeschelde: measured, just downstream of the tidal limit (spec section 4 default).
- Schelle calc/Zeeschelde: computed total Scheldt discharge incl. tributaries (Rupel, Dender, ...),
  kept for Phase 4 in case the upstream boundary or lateral inflows need it.

Usage: python -m zeeland.ingest.waterinfo_be
"""

import logging

import pandas as pd
import requests

from zeeland.ingest.common import (
    PERIOD_END,
    PERIOD_START,
    is_current,
    record,
    source_dir,
    write_source_md,
)

log = logging.getLogger(__name__)

SOURCE = "waterinfo_be"
KIWIS = "https://hicws.vlaanderen.be/KiWIS/KiWIS"
SERIES = {
    "melle_q_daily": {"ts_id": "72591010", "station": "Melle tij/Zeeschelde (zes57a-1066)"},
    "schelle_calc_q_daily": {
        "ts_id": "83735010",
        "station": "Schelle calc/Zeeschelde (zes29f-1066)",
    },
}


def fetch(ts_id: str, start: str, end: str) -> pd.DataFrame:
    params = {
        "service": "kisters",
        "type": "queryServices",
        "datasource": "4",
        "request": "getTimeseriesValues",
        "format": "json",
        "ts_id": ts_id,
        "from": start,
        "to": end,
        "returnfields": "Timestamp,Value,Quality Code",
    }
    r = requests.get(KIWIS, params=params, timeout=120)
    r.raise_for_status()
    block = r.json()[0]
    df = pd.DataFrame(block["data"], columns=["time", "discharge_m3s", "quality_code"])
    return df.set_index("time")


def ingest() -> None:
    out = source_dir(SOURCE)
    for name, s in SERIES.items():
        path = out / f"{name}.csv"
        if is_current(path):
            log.info("skip %s (unchanged)", path.name)
            continue
        df = fetch(s["ts_id"], PERIOD_START, PERIOD_END)
        if df.empty:
            raise ValueError(f"no data for {name} (ts_id {s['ts_id']})")
        df.to_csv(path)
        record(path)
        log.info("wrote %s (%d values)", path.name, len(df))

    series = "; ".join(f"`{n}.csv`: {s['station']}, ts_id {s['ts_id']}" for n, s in SERIES.items())
    write_source_md(
        out,
        title="Scheldt discharge, daily mean",
        origin=f"Hydrologisch Informatiecentrum (HIC, Flanders Hydraulics) KiWIS, {KIWIS}, "
        "datasource 4, ts_name DagGem",
        licence="Flemish government open data (waterinfo.be); exact licence to confirm before "
        "redistribution",
        citation="Waterinfo.be / Hydrologisch Informatiecentrum, Waterbouwkundig Laboratorium",
        units="m3 s-1",
        datum="n/a",
        time_zone="Timestamps as delivered with source offset (+01:00)",
        notes=f"Series: {series}. Quality codes are KiWIS codes as delivered.",
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ingest()


if __name__ == "__main__":
    main()
