"""EMODnet Bathymetry DTM (2022 release) over the model domain via WCS, as delivered (GeoTIFF).

Usage: python -m zeeland.ingest.emodnet
"""

import logging

from zeeland.ingest.common import DOMAIN, download_file, source_dir, write_source_md

log = logging.getLogger(__name__)

SOURCE = "emodnet"
WCS = "https://ows.emodnet-bathymetry.eu/wcs"
COVERAGE = "emodnet__mean_2022"
MARGIN = 0.25  # degrees around the model domain, for interpolation at the edges


def bounds() -> tuple[float, float, float, float]:
    west, south, east, north = DOMAIN
    return west - MARGIN, south - MARGIN, east + MARGIN, north + MARGIN


def ingest() -> None:
    out = source_dir(SOURCE)
    west, south, east, north = bounds()
    params = {
        "service": "WCS",
        "version": "2.0.1",
        "request": "GetCoverage",
        "coverageId": COVERAGE,
        "subset": [f"Lat({south},{north})", f"Long({west},{east})"],
        "format": "image/tiff",
    }
    path = download_file(WCS, out / f"{COVERAGE}.tif", params=params)
    log.info("have %s", path.name)
    write_source_md(
        out,
        title="EMODnet Bathymetry Digital Terrain Model, 2022 release (mean depth)",
        origin=f"EMODnet Bathymetry WCS {WCS}, coverage `{COVERAGE}`",
        licence="EMODnet data policy: free and open, attribution required "
        "(confirm exact terms before redistribution)",
        citation="EMODnet Bathymetry Consortium (2022): EMODnet Digital Bathymetry (DTM 2022). "
        "DOI: 10.12770/ff3aff8a-cff1-44a3-a2c8-1910bf109f85 (from memory; confirm)",
        units="m, elevation positive up (sea floor negative)",
        datum="LAT (Lowest Astronomical Tide), as stated for the EMODnet DTM; convert to NAP "
        "in Phase 2",
        time_zone="n/a",
        notes=f"WGS84 (EPSG:4326), 1/960 degree (~115 m). Bounds W/S/E/N = {bounds()} "
        f"(model domain + {MARGIN} degree).",
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ingest()


if __name__ == "__main__":
    main()
