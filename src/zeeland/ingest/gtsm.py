"""GTSM v3 reanalysis total water level (10-min) from the Copernicus CDS, cut to the model area.

Each monthly global zip (~230 MB) is downloaded, cut to the points inside the model domain + 1
degree, written as a compressed NetCDF, then deleted (owner decision 2026-11-30). The zip's
SHA-256 stays in checksums.json so the subset can be traced to the download.

Needs CDSAPI_URL and CDSAPI_KEY and the dataset licence accepted on the CDS.

Usage: python -m zeeland.ingest.gtsm [--start YYYY-MM] [--end YYYY-MM]   (end inclusive)
"""

import argparse
import logging
import zipfile
from pathlib import Path

import cdsapi
import pandas as pd
import xarray as xr

from zeeland.ingest.common import (
    DOMAIN,
    PERIOD_END,
    PERIOD_START,
    is_current,
    record,
    require_env,
    sha256_file,
    source_dir,
    write_source_md,
)

log = logging.getLogger(__name__)

SOURCE = "gtsm"
DATASET = "sis-water-level-change-timeseries-cmip6"
VERSION = "v3"
MARGIN = 1.0


def request(month: pd.Period) -> dict:
    return {
        "variable": ["total_water_level"],
        "experiment": ["reanalysis"],
        "temporal_aggregation": ["10_min"],
        "year": [f"{month.year}"],
        "month": [f"{month.month:02d}"],
        "version": [VERSION],
    }


def subset(ds: xr.Dataset) -> xr.Dataset:
    west, south, east, north = DOMAIN
    x, y = ds["station_x_coordinate"], ds["station_y_coordinate"]
    inside = (
        (x >= west - MARGIN) & (x <= east + MARGIN) & (y >= south - MARGIN) & (y <= north + MARGIN)
    )
    return ds.isel(stations=inside.values)


def subset_zip(zip_path: Path, dest: Path) -> None:
    with zipfile.ZipFile(zip_path) as zf:
        names = [n for n in zf.namelist() if n.endswith(".nc")]
        if len(names) != 1:
            raise ValueError(f"expected one .nc in {zip_path.name}, found {names}")
        nc = Path(zf.extract(names[0], zip_path.parent))
    try:
        with xr.open_dataset(nc) as ds:
            sub = subset(ds).load()
        sub.attrs["history"] = (
            f"{sub.attrs.get('history', '')}; cut to model domain + {MARGIN} deg "
            f"(DOMAIN={DOMAIN}) by zeeland.ingest.gtsm from {zip_path.name}"
        )
        tmp = dest.with_suffix(".nc.part")
        sub.to_netcdf(tmp, encoding={"waterlevel": {"zlib": True, "complevel": 4}})
        tmp.replace(dest)
    finally:
        nc.unlink(missing_ok=True)


def ingest(start: str, end: str) -> None:
    require_env("CDSAPI_URL", "CDSAPI_KEY")
    out = source_dir(SOURCE)
    client = cdsapi.Client(quiet=True, progress=False)
    for month in pd.period_range(start, end, freq="M"):
        dest = out / f"gtsm_{month.year}_{month.month:02d}.nc"
        if is_current(dest):
            log.info("skip %s (unchanged)", dest.name)
            continue
        zip_path = out / f"gtsm_{month.year}_{month.month:02d}.zip"
        client.retrieve(DATASET, request(month), str(zip_path))
        zip_sha = sha256_file(zip_path)
        subset_zip(zip_path, dest)
        record(zip_path, zip_sha)
        zip_path.unlink()
        record(dest)
        log.info("wrote %s (zip sha256 %s, zip deleted)", dest.name, zip_sha[:12])

    write_source_md(
        out,
        title="GTSM v3 reanalysis total water level, 10-min, cut to the model area",
        origin=f"Copernicus Climate Data Store, dataset `{DATASET}`, experiment reanalysis, "
        f"temporal_aggregation 10_min, version {VERSION}; produced by Deltares (GTSMv3 forced "
        "with ERA5)",
        licence="Copernicus Products License (CC-BY 4.0); accepted on the CDS by the owner",
        citation="Muis, S. et al. (2022): Global sea level change time series from 1950 to 2050 "
        "derived from reanalysis and high resolution CMIP6 climate projections. Copernicus "
        "Climate Change Service (C3S) Climate Data Store (CDS), DOI: 10.24381/cds.a6d42d60",
        units="m",
        datum="GTSM model mean sea level (`sea_surface_height_above_mean_sea_level`), NOT NAP; "
        "convert in Phase 2 and record the offset",
        time_zone="UTC",
        notes=f"Points kept: inside DOMAIN={DOMAIN} (W, S, E, N) + {MARGIN} degree. Monthly "
        "global zips are deleted after cutting (owner decision 2026-11-30, see decision log); "
        "their SHA-256 is kept in `checksums.json` under `gtsm_YYYY_MM.zip`.",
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
