"""One-off correction (2026-12-03): the `boundary` provenance attribute of stored runs.

Until 2026-12-03, `provenance()` wrote "GTSM total water level" as the boundary of every run.
Campaign runs used the tide-only boundary (`boundary: tide` in their campaign summaries).
This script sets the attribute of each stored run whose campaign summary says `tide`, adds a
dated note to the run, appends to the master history and checks that /stations is unchanged.
Only attributes change; no data. Idempotent.

Usage: python scripts/fix_run_boundary.py SUMMARY.json [SUMMARY.json ...]
"""

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path

import zarr

from zeeland.master.io import MASTER, group_checksum
from zeeland.model.sfincs import BOUNDARY_TEXT

OLD = "master /boundary water_level (GTSM total water level, m NAP)"
NOTE = (
    "boundary corrected {date}: provenance() wrote the GTSM total water level text for every "
    "run until then; this run used boundary: tide (campaign summary {summary})"
)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("summaries", nargs="+", type=Path)
    args = parser.parse_args()
    date = datetime.now(UTC).strftime("%Y-%m-%d")
    tide = {
        r["run_id"]: s.name
        for s in args.summaries
        for r in json.loads(s.read_text())["runs"]
        if r.get("boundary") == "tide"
    }
    before = group_checksum("stations")
    root = zarr.open_group(str(MASTER), mode="r+")
    fixed = []
    for run_id in sorted(root["runs"].group_keys()):
        attrs = root["runs"][run_id].attrs
        if run_id in tide and attrs.get("boundary") == OLD:
            attrs.update(
                boundary=BOUNDARY_TEXT["tide"],
                boundary_note=NOTE.format(date=date, summary=tide[run_id]),
            )
            fixed.append(run_id)
    if fixed:
        stamp = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        root.attrs["history"] = (
            root.attrs["history"] + f"\n{stamp}: fix_run_boundary: `boundary` attribute of "
            f"{len(fixed)} runs set to the tide-only text ({', '.join(fixed)})"
        )
        zarr.consolidate_metadata(str(MASTER))
    if group_checksum("stations") != before:
        raise RuntimeError("/stations changed")
    print(f"corrected {len(fixed)} runs: {', '.join(fixed) or '-'}")


if __name__ == "__main__":
    main()
