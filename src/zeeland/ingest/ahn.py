"""AHN bare-ground elevation (DTM) at 5 m over the model domain, from the PDOK WCS.

The WCS coverage `dtm_05m` is AHN at 0.5 m; the server averages it to 5 m
(scaleFactor=0.1, interpolation=AVERAGE). Tiles of 5 km x 5 km in RD New (EPSG:28992).

Usage: python -m zeeland.ingest.ahn
"""

import logging
import math

from pyproj import Transformer

from zeeland.ingest.common import DOMAIN, download_file, source_dir, write_source_md

log = logging.getLogger(__name__)

SOURCE = "ahn"
WCS = "https://service.pdok.nl/rws/ahn/wcs/v1_0"
COVERAGE = "dtm_05m"
TILE = 5000  # m
COVERAGE_EXTENT = (10000, 306250, 280000, 618750)  # RD x/y min/max from DescribeCoverage


def rd_bounds() -> tuple[int, int, int, int]:
    """Model domain in RD New, snapped outward to the tile size and clipped to AHN coverage."""
    west, south, east, north = DOMAIN
    to_rd = Transformer.from_crs("EPSG:4326", "EPSG:28992", always_xy=True)
    xs, ys = to_rd.transform([west, east, west, east], [south, south, north, north])
    xmin = max(math.floor(min(xs) / TILE) * TILE, COVERAGE_EXTENT[0])
    ymin = max(math.floor(min(ys) / TILE) * TILE, COVERAGE_EXTENT[1])
    xmax = min(math.ceil(max(xs) / TILE) * TILE, COVERAGE_EXTENT[2])
    ymax = min(math.ceil(max(ys) / TILE) * TILE, COVERAGE_EXTENT[3])
    return xmin, ymin, xmax, ymax


def tiles() -> list[tuple[int, int]]:
    xmin, ymin, xmax, ymax = rd_bounds()
    return [(x, y) for x in range(xmin, xmax, TILE) for y in range(ymin, ymax, TILE)]


def ingest() -> None:
    out = source_dir(SOURCE)
    todo = tiles()
    for i, (x, y) in enumerate(todo, 1):
        params = {
            "service": "WCS",
            "version": "2.0.1",
            "request": "GetCoverage",
            "coverageId": COVERAGE,
            "subset": [f"x({x},{x + TILE})", f"y({y},{y + TILE})"],
            "format": "image/tiff",
            "scaleFactor": "0.1",
            "interpolation": "AVERAGE",
        }
        download_file(WCS, out / f"ahn_dtm_5m_{x}_{y}.tif", params=params)
        if i % 50 == 0:
            log.info("%d / %d tiles", i, len(todo))
    write_source_md(
        out,
        title="AHN bare-ground elevation (DTM), averaged to 5 m",
        origin=f"PDOK WCS {WCS}, coverage `{COVERAGE}` (AHN 0.5 m), server-side averaged to 5 m "
        "(scaleFactor=0.1, interpolation=AVERAGE)",
        licence="CC0 (AHN open data via PDOK; confirm before redistribution)",
        citation="Actueel Hoogtebestand Nederland (AHN), Rijkswaterstaat / Het Waterschapshuis",
        units="m",
        datum="NAP",
        time_zone="n/a",
        notes=f"RD New (EPSG:28992), {TILE // 1000} km tiles named by lower-left x_y; tile bounds "
        f"{rd_bounds()} = model domain {DOMAIN} snapped to tiles. Nodata 3.4028235e+38 (sea, "
        "outside NL). Survey release (AHN4/AHN5) per area as served by PDOK; record when "
        "building the grid.",
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ingest()


if __name__ == "__main__":
    main()
