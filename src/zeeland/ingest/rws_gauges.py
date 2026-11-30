"""Rijkswaterstaat tide gauge water levels (10-min, NAP) via ddlpy (PyPI: rws-ddlpy).

Raw files keep the data as delivered: values in cm, timestamps with the source UTC offset
(MET, +01:00), RWS quality code and status. Conversion to m and UTC happens in Phase 2.

Usage: python -m zeeland.ingest.rws_gauges [--stations CODE ...] [--start YYYY] [--end YYYY]
"""

import argparse
import logging

import ddlpy
import pandas as pd

from zeeland.ingest.common import (
    PERIOD_END,
    PERIOD_START,
    is_current,
    record,
    source_dir,
    write_source_md,
)

log = logging.getLogger(__name__)

SOURCE = "rws_gauges"

# Spec section 4 minimum set, plus three North Sea coastal stations.
STATIONS = [
    "vlissingen",
    "terneuzen",
    "hansweert",
    "rilland.bath",
    "oosterschelde.roompotsluis.buiten",
    "stavenisse",
    "cadzand.2",
    "westkapelle",
    "brouwersdam.brouwershavensegat.2",
]

COLUMNS = {
    "Meetwaarde.Waarde_Numeriek": "water_level_cm",
    "WaarnemingMetadata.Kwaliteitswaardecode": "quality_code",
    "WaarnemingMetadata.Statuswaarde": "status",
}


def select_locations(locations: pd.DataFrame) -> pd.DataFrame:
    """Measured 10-min water level w.r.t. NAP in surface water (not extremes, not astro)."""
    sel = locations[
        (locations["Grootheid.Code"] == "WATHTE")
        & (locations["Hoedanigheid.Code"] == "NAP")
        & (locations["Compartiment.Code"] == "OW")
        & (locations["ProcesType"] == "meting")
        & (locations["Groepering.Code"].fillna("") == "")
    ]
    return sel[~sel.index.duplicated(keep=False)]


def to_raw_frame(measurements: pd.DataFrame) -> pd.DataFrame:
    df = measurements[list(COLUMNS)].rename(columns=COLUMNS)
    df.index.name = "time"
    return df


def fetch_station_year(location: pd.Series, year: int) -> pd.DataFrame:
    m = ddlpy.measurements(location, f"{year}-01-01", f"{year + 1}-01-01")
    return to_raw_frame(m) if not m.empty else pd.DataFrame()


def ingest(stations: list[str], start_year: int, end_year: int) -> None:
    out = source_dir(SOURCE)
    locations = select_locations(ddlpy.locations())
    unknown = [s for s in stations if s not in locations.index]
    if unknown:
        raise ValueError(f"No unique 10-min NAP water level series for: {unknown}")

    meta = locations.loc[stations, ["Naam", "Lat", "Lon", "Coordinatenstelsel", "Eenheid.Code"]]
    meta.index.name = "station_id"
    meta.to_csv(out / "stations.csv")

    for code in stations:
        for year in range(start_year, end_year + 1):
            path = out / f"{code}_{year}.parquet"
            if is_current(path):
                log.info("skip %s (unchanged)", path.name)
                continue
            df = fetch_station_year(locations.loc[code], year)
            if df.empty:
                log.warning("no data: %s %s", code, year)
                continue
            df.to_parquet(path)
            record(path)
            log.info("wrote %s (%d values)", path.name, len(df))

    write_source_md(
        out,
        title="Rijkswaterstaat tide gauge water levels",
        origin="Rijkswaterstaat WaterWebservices (DDL/ddapi20), "
        "https://waterwebservices.rijkswaterstaat.nl/, via ddlpy (PyPI: rws-ddlpy)",
        licence="Rijkswaterstaat open data; exact licence to confirm before redistribution",
        citation="Rijkswaterstaat, Waterinfo / WaterWebservices, water levels (WATHTE, NAP)",
        units="cm (column water_level_cm), as delivered",
        datum="NAP",
        time_zone="MET (UTC+01:00), timestamps stored with offset as delivered",
        notes="Selection: Grootheid WATHTE, Hoedanigheid NAP, Compartiment OW, ProcesType meting, "
        "no Groepering (excludes HW/LW extremes). One file per station per year; "
        "`stations.csv` holds names and ETRS89 positions. quality_code and status are RWS codes "
        "(e.g. 00 = normal value; status 'Gecontroleerd' = checked).",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stations", nargs="+", default=STATIONS)
    parser.add_argument("--start", type=int, default=int(PERIOD_START[:4]))
    parser.add_argument("--end", type=int, default=int(PERIOD_END[:4]) - 1)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ingest(args.stations, args.start, args.end)


if __name__ == "__main__":
    main()
