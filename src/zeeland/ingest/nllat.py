"""NLLAT2018: NAP height above LAT (m) from the Dutch Hydrographic Service INSPIRE WFS.

Used in Phase 4 to convert EMODnet depths (relative to LAT) to NAP. Points over the domain
plus a 1-degree margin are saved as delivered to data/raw/nllat/nllat2018_points.csv.

Usage: python -m zeeland.ingest.nllat
"""

import logging

import pandas as pd
import requests

from zeeland.ingest.common import DOMAIN, record, source_dir, write_source_md

log = logging.getLogger(__name__)

SOURCE = "nllat"
WFS = "https://inspire.bathy.online/geoserver/NAP_LAT/wfs"
LAYER = "NAP_LAT:OF.MultiPointObservation"
MARGIN = 1.0
PAGE = 10000


def bbox() -> str:
    """WFS 2.0 bbox in EPSG:4326 axis order (lat, lon)."""
    west, south, east, north = DOMAIN
    return (
        f"{south - MARGIN},{west - MARGIN},{north + MARGIN},{east + MARGIN},"
        "urn:ogc:def:crs:EPSG::4326"
    )


def fetch_page(start: int) -> list[dict]:
    params = {
        "service": "WFS",
        "version": "2.0.0",
        "request": "GetFeature",
        "typeNames": LAYER,
        "bbox": bbox(),
        "outputFormat": "application/json",
        "count": PAGE,
        "startIndex": start,
        "sortBy": "Latitude,Longitude",
    }
    r = requests.get(WFS, params=params, timeout=300, headers={"User-Agent": "zeeland-tides"})
    r.raise_for_status()
    return [f["properties"] for f in r.json()["features"]]


def ingest() -> None:
    out = source_dir(SOURCE)
    rows, start = [], 0
    while True:
        page = fetch_page(start)
        rows += page
        log.info("fetched %d points", len(rows))
        if len(page) < PAGE:
            break
        start += PAGE
    df = pd.DataFrame(rows)[
        ["Longitude", "Latitude", "Height", "phenomenonTime", "absoluteOrExternalAccuracy"]
    ].rename(
        columns={
            "Longitude": "lon",
            "Latitude": "lat",
            "Height": "nap_above_lat_m",
            "phenomenonTime": "reference_date",
            "absoluteOrExternalAccuracy": "accuracy",
        }
    )
    if df.duplicated(["lon", "lat"]).any():
        raise ValueError("Duplicate NLLAT points: paging is not stable")
    path = out / "nllat2018_points.csv"
    df.to_csv(path, index=False)
    record(path)
    log.info("wrote %s (%d points)", path.name, len(df))

    write_source_md(
        out,
        title="NLLAT2018: NAP above LAT",
        origin=f"Dienst der Hydrografie (Defensie) INSPIRE WFS {WFS}, layer {LAYER}; "
        "also distributed as 'NLLAT2018 Applicatie' on defensie.nl",
        licence="Free (WFS: fees none, no access constraints stated); not for navigation; "
        "confirm terms before redistribution",
        citation="NLLAT2018, Dienst der Hydrografie; NEVREF project, Delft University of "
        "Technology (STW/NWO)",
        units="m (nap_above_lat_m: NAP quasi-geoid height minus LAT height, both above ETRS89)",
        datum="Separation NAP - LAT (LAT is named ALAT in Dutch products since 2026-01-01; "
        "surface unchanged)",
        time_zone="n/a",
        notes=f"Points in DOMAIN={DOMAIN} (W, S, E, N) + {MARGIN} degree, WGS84 lon/lat as "
        "delivered. Stated accuracy per point in `accuracy`. To convert an elevation relative to "
        "LAT into NAP: z_NAP = z_LAT - nap_above_lat_m.",
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ingest()


if __name__ == "__main__":
    main()
