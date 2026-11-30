"""Rijkswaterstaat vaklodingen (20 m bed levels, all survey years) for tiles in the model domain.

Files come from the Deltares OpenEarth THREDDS server, whole files as delivered. Tiles are found
from the THREDDS catalog listing plus each file's x/y range (the server's catalog.nc truncates
its urlPath strings to 64 bytes, so it cannot be used to build file URLs).

Usage: python -m zeeland.ingest.vaklodingen
"""

import logging
import re

import requests
import xarray as xr
from pyproj import Transformer

from zeeland.ingest.common import DOMAIN, download_file, source_dir, write_source_md

log = logging.getLogger(__name__)

SOURCE = "vaklodingen"
THREDDS = "https://opendap.deltares.nl/thredds"
FOLDER = "opendap/rijkswaterstaat/vaklodingen"


def list_files() -> list[str]:
    xml = requests.get(f"{THREDDS}/catalog/{FOLDER}/catalog.xml", timeout=60).text
    return sorted(set(re.findall(r'name="(vaklodingenKB[^"]+\.nc)"', xml)))


def domain_rd() -> tuple[float, float, float, float]:
    west, south, east, north = DOMAIN
    to_rd = Transformer.from_crs("EPSG:4326", "EPSG:28992", always_xy=True)
    xs, ys = to_rd.transform([west, east, west, east], [south, south, north, north])
    return min(xs), min(ys), max(xs), max(ys)


def overlaps(x_range: tuple[float, float], y_range: tuple[float, float]) -> bool:
    x0, y0, x1, y1 = domain_rd()
    return x_range[1] >= x0 and x_range[0] <= x1 and y_range[1] >= y0 and y_range[0] <= y1


def tiles_in_domain() -> list[str]:
    hits = []
    for name in list_files():
        with xr.open_dataset(f"{THREDDS}/dodsC/{FOLDER}/{name}") as ds:
            x, y = ds["x"].values, ds["y"].values
            if overlaps((x.min(), x.max()), (y.min(), y.max())):
                hits.append(name)
    return hits


def ingest() -> None:
    out = source_dir(SOURCE)
    names = tiles_in_domain()
    log.info("%d tiles overlap the model domain", len(names))
    for name in names:
        download_file(f"{THREDDS}/fileServer/{FOLDER}/{name}", out / name)
    (out / "tiles.txt").write_text("\n".join(names) + "\n")
    write_source_md(
        out,
        title="Rijkswaterstaat vaklodingen (bed level surveys)",
        origin=f"Deltares OpenEarth THREDDS {THREDDS}/catalog/{FOLDER}/catalog.html "
        "(data: Rijkswaterstaat)",
        licence="Per the files' metadata: 'These data can be used freely for research purposes "
        "provided that the following source is acknowledged: Rijkswaterstaat.' Research use "
        "only: owner to confirm before any redistribution",
        citation="Rijkswaterstaat, vaklodingen, via Deltares OpenEarth",
        units="m, positive up",
        datum="NAP",
        time_zone="Survey dates as days since 1970-01-01 (dates only)",
        notes="RD New (EPSG:28992), 20 m grid, one file per kaartblad with all survey years "
        f"(time dimension). {len(names)} tiles overlapping model domain {DOMAIN}: see "
        "`tiles.txt`. Survey years per area are recorded when building the grid (Phase 4).",
    )


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    ingest()


if __name__ == "__main__":
    main()
