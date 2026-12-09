"""Oosterscheldekering gate positions and barrier axis from OpenStreetMap.

OpenStreetMap maps each of the 62 gates of the barrier as a short way (`waterway=security_lock`)
across its opening. This module downloads the OSM data of a small box around the barrier (OSM
API 0.6 `map` call), keeps the gate ways, and groups them into the three openings. Groups are
split where consecutive gates are more than `SPLIT_M` apart, and named from north to south. The
group sizes are checked against the gate counts in `structures.yaml` (Hammen 15, Schaar van
Roggenplaat 16, Roompot 31).

The barrier axis is the N57 road on top of the barrier: the shortest path along `highway=primary`
ways between the southernmost and northernmost road nodes in the box (both on land, Noord-Beveland
and Schouwen). The model uses it for the closed dam sections between the openings.

Only the gate geometry (way id, version, timestamp, two end points) and the axis line are
stored; the rest of the download, which includes OSM contributor names, is not kept.

Usage: python -m zeeland.ingest.osm_barrier
Writes data/raw/structures/osm/oosterscheldekering_gates.geojson, SOURCE.md and checksums.
"""

import json
import logging
import xml.etree.ElementTree as ET

import numpy as np
import requests
import yaml
from pyproj import Geod
from scipy import sparse

from zeeland.ingest.common import record, source_dir, write_source_md

log = logging.getLogger(__name__)

BBOX = (3.66, 51.60, 3.73, 51.68)  # lon/lat: the barrier from Schouwen to Noord-Beveland
URL = "https://api.openstreetmap.org/api/0.6/map?bbox={},{},{},{}"
OPENINGS = ("hammen", "schaar", "roompot")  # north to south
SPLIT_M = 300.0
GEOD = Geod(ellps="WGS84")


def parse(osm_xml: bytes) -> tuple[dict, list]:
    root = ET.fromstring(osm_xml)
    nodes = {n.get("id"): (float(n.get("lon")), float(n.get("lat"))) for n in root.iter("node")}
    return nodes, list(root.iter("way"))


def gate_ways(nodes: dict, ways: list) -> list[dict]:
    gates = []
    for w in ways:
        tags = {t.get("k"): t.get("v") for t in w.iter("tag")}
        if tags.get("waterway") != "security_lock":
            continue
        pts = [nodes[nd.get("ref")] for nd in w.iter("nd")]
        gates.append(
            {
                "id": int(w.get("id")),
                "version": int(w.get("version")),
                "timestamp": w.get("timestamp"),
                "start": pts[0],
                "end": pts[-1],
            }
        )
    return gates


def barrier_axis(nodes: dict, ways: list) -> list[tuple[float, float]]:
    """Shortest path along primary roads from the southernmost to the northernmost road node."""
    edges = []
    for w in ways:
        tags = {t.get("k"): t.get("v") for t in w.iter("tag")}
        if tags.get("highway") == "primary":
            refs = [nd.get("ref") for nd in w.iter("nd")]
            edges += list(zip(refs[:-1], refs[1:], strict=True))
    ids = sorted({n for e in edges for n in e})
    index = {n: i for i, n in enumerate(ids)}
    a = np.array([nodes[e[0]] for e in edges])
    b = np.array([nodes[e[1]] for e in edges])
    _, _, length = GEOD.inv(a[:, 0], a[:, 1], b[:, 0], b[:, 1])
    i, j = [index[e[0]] for e in edges], [index[e[1]] for e in edges]
    graph = sparse.coo_matrix((length, (i, j)), shape=(len(ids), len(ids))).tocsr()
    lat = np.array([nodes[n][1] for n in ids])
    start, end = int(lat.argmin()), int(lat.argmax())
    _, pred = sparse.csgraph.dijkstra(graph, directed=False, indices=start,
                                      return_predecessors=True)  # fmt: skip
    path = [end]
    while path[-1] != start:
        if pred[path[-1]] < 0:
            raise ValueError("barrier road is not connected")
        path.append(int(pred[path[-1]]))
    return [nodes[ids[k]] for k in reversed(path)]


def group_openings(gates: list[dict]) -> dict[str, list[dict]]:
    """Split gates into openings at gaps larger than SPLIT_M, north to south."""
    mid = np.array([[(g["start"][0] + g["end"][0]) / 2, (g["start"][1] + g["end"][1]) / 2]
                    for g in gates])  # fmt: skip
    order = np.argsort(-mid[:, 1])
    mid = mid[order]
    _, _, gap = GEOD.inv(mid[:-1, 0], mid[:-1, 1], mid[1:, 0], mid[1:, 1])
    cuts = np.flatnonzero(np.asarray(gap) > SPLIT_M) + 1
    groups = np.split(np.array(order), cuts)
    if len(groups) != len(OPENINGS):
        raise ValueError(f"expected {len(OPENINGS)} openings, found {len(groups)}")
    return {name: [gates[i] for i in idx] for name, idx in zip(OPENINGS, groups, strict=True)}


def check_counts(openings: dict[str, list[dict]], structures_yaml) -> None:
    values = yaml.safe_load(structures_yaml.read_text())["oosterscheldekering"]
    for name, gates in openings.items():
        expected = values[f"gates_{name}"]["value"]
        if len(gates) != expected:
            raise ValueError(f"{name}: {len(gates)} gates in OSM, {expected} in structures.yaml")


def to_geojson(openings: dict[str, list[dict]], axis: list) -> dict:
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": axis},
            "properties": {"kind": "axis", "source": "highway=primary (N57), south to north"},
        }
    ]
    for name, gates in openings.items():
        for i, g in enumerate(gates):
            _, _, length = GEOD.inv(*g["start"], *g["end"])
            features.append({
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [g["start"], g["end"]]},
                "properties": {"kind": "gate", "opening": name, "gate": i + 1,
                               "osm_way_id": g["id"],
                               "osm_version": g["version"], "osm_timestamp": g["timestamp"],
                               "length_m": round(float(length), 1)},
            })  # fmt: skip
    return {"type": "FeatureCollection", "features": features}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    out = source_dir("structures") / "osm"
    out.mkdir(parents=True, exist_ok=True)
    r = requests.get(URL.format(*BBOX), timeout=300, headers={"User-Agent": "zeeland-tides/0.1"})
    r.raise_for_status()
    nodes, ways = parse(r.content)
    openings = group_openings(gate_ways(nodes, ways))
    axis = barrier_axis(nodes, ways)
    check_counts(openings, source_dir("structures") / "structures.yaml")
    path = out / "oosterscheldekering_gates.geojson"
    path.write_text(json.dumps(to_geojson(openings, axis), indent=1) + "\n")
    record(path)
    write_source_md(
        out,
        title="Oosterscheldekering gate positions and axis (OpenStreetMap)",
        origin=f"OpenStreetMap API 0.6, map call for bbox {BBOX} (lon/lat); ways tagged "
        "waterway=security_lock (gates) and highway=primary (axis)",
        licence="Open Database License (ODbL) 1.0. Attribution required: "
        "(c) OpenStreetMap contributors. Derived databases that are shared publicly must be "
        "offered under the ODbL.",
        citation="(c) OpenStreetMap contributors, https://www.openstreetmap.org/copyright",
        units="degrees (WGS84 lon/lat); length_m in metres",
        datum="n/a (horizontal positions only)",
        time_zone="UTC (osm_timestamp)",
        notes="One feature per gate: a line across its opening, between the two piers. Openings "
        f"from north to south: {', '.join(f'{k} {len(v)}' for k, v in openings.items())}. Gate "
        "counts checked against structures.yaml. One more feature (kind=axis) is the barrier axis: "
        "the N57 road on the barrier, from land on Noord-Beveland to land on Schouwen. Only this "
        "geometry and OSM way id, version and timestamp are stored; contributor names in the "
        "download are not kept.",
    )
    log.info("wrote %s: %s, axis %d points", path, {k: len(v) for k, v in openings.items()},
             len(axis))  # fmt: skip


if __name__ == "__main__":
    main()
