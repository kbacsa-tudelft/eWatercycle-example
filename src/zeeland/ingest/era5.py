"""ERA5 hourly 10 m wind and mean sea-level pressure from the Copernicus CDS, one file per month.

Needs CDSAPI_URL and CDSAPI_KEY in the environment and the ERA5 licence accepted on the CDS.
Area: model domain + 1 degree margin (spec section 4).

Usage: python -m zeeland.ingest.era5 [--start YYYY-MM] [--end YYYY-MM]   (end inclusive)
"""

import argparse
import logging

import cdsapi
import pandas as pd

from zeeland.ingest.common import (
    DOMAIN,
    PERIOD_END,
    PERIOD_START,
    is_current,
    record,
    require_env,
    source_dir,
    write_source_md,
)

log = logging.getLogger(__name__)

SOURCE = "era5"
DATASET = "reanalysis-era5-single-levels"
VARIABLES = [
    "10m_u_component_of_wind",
    "10m_v_component_of_wind",
    "mean_sea_level_pressure",
]
MARGIN = 1.0


def area() -> list[float]:
    """CDS area order: north, west, south, east."""
    west, south, east, north = DOMAIN
    return [north + MARGIN, west - MARGIN, south - MARGIN, east + MARGIN]


def request(month: pd.Period) -> dict:
    return {
        "product_type": ["reanalysis"],
        "variable": VARIABLES,
        "year": [f"{month.year}"],
        "month": [f"{month.month:02d}"],
        "day": [f"{d:02d}" for d in range(1, month.days_in_month + 1)],
        "time": [f"{h:02d}:00" for h in range(24)],
        "area": area(),
        "data_format": "netcdf",
        "download_format": "unarchived",
    }


def ingest(start: str, end: str) -> None:
    require_env("CDSAPI_URL", "CDSAPI_KEY")
    out = source_dir(SOURCE)
    client = cdsapi.Client(quiet=True)
    for month in pd.period_range(start, end, freq="M"):
        path = out / f"era5_{month.year}_{month.month:02d}.nc"
        if is_current(path):
            log.info("skip %s (unchanged)", path.name)
            continue
        tmp = path.with_suffix(".nc.part")
        client.retrieve(DATASET, request(month), str(tmp))
        tmp.replace(path)
        record(path)
        log.info("wrote %s", path.name)

    write_source_md(
        out,
        title="ERA5 hourly 10 m wind and mean sea-level pressure",
        origin=f"Copernicus Climate Data Store, dataset `{DATASET}`, via cdsapi",
        licence="Copernicus licence (CC-BY 4.0); accepted on the CDS by the owner",
        citation="Hersbach, H. et al. (2023): ERA5 hourly data on single levels from 1940 to "
        "present. Copernicus Climate Change Service (C3S) Climate Data Store (CDS), "
        "DOI: 10.24381/cds.adbb2d47",
        units="u10, v10: m s-1; msl: Pa",
        datum="n/a (msl = mean sea-level pressure)",
        time_zone="UTC",
        notes=f"Variables: {', '.join(VARIABLES)}. Area N/W/S/E = {area()} "
        "(provisional model domain + 1 degree). One NetCDF file per month, hourly, 0.25 degree.",
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start", default=PERIOD_START[:7])
    parser.add_argument("--end", default=str(pd.Period(PERIOD_END[:7], "M") - 1))
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ingest(args.start, args.end)


if __name__ == "__main__":
    main()
