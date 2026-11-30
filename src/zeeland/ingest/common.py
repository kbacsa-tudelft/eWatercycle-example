"""Shared ingest helpers: paths, checksum manifest, downloads, SOURCE.md, credentials."""

import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

import requests

REPO_ROOT = Path(__file__).resolve().parents[3]
RAW_DIR = REPO_ROOT / "data" / "raw"

# Default period (spec section 4); end is exclusive.
PERIOD_START = "2018-01-01"
PERIOD_END = "2024-01-01"

# Provisional model domain (spec section 7 defaults), WGS84 degrees: west, south, east, north.
# Replace with the grid extent once Phase 4 Stage A defines it.
DOMAIN = (2.5, 51.0, 4.5, 52.0)

MANIFEST = "checksums.json"


def source_dir(source: str) -> Path:
    path = RAW_DIR / source
    path.mkdir(parents=True, exist_ok=True)
    return path


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _load_manifest(directory: Path) -> dict[str, str]:
    file = directory / MANIFEST
    return json.loads(file.read_text()) if file.exists() else {}


def is_current(path: Path) -> bool:
    """True if `path` exists and its checksum matches the one recorded when it was written."""
    if not path.exists():
        return False
    recorded = _load_manifest(path.parent).get(path.name)
    return recorded is not None and recorded == sha256_file(path)


def record(path: Path, checksum: str | None = None) -> str:
    """Record the checksum of `path` (or a given checksum, e.g. of a deleted source file)."""
    checksum = checksum or sha256_file(path)
    manifest = _load_manifest(path.parent)
    manifest[path.name] = checksum
    (path.parent / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
    return checksum


def download_file(url: str, dest: Path, **request_kwargs) -> Path:
    """Stream `url` to `dest` unless an identical copy is already there."""
    if is_current(dest):
        return dest
    tmp = dest.with_suffix(dest.suffix + ".part")
    with requests.get(url, stream=True, timeout=300, **request_kwargs) as r:
        r.raise_for_status()
        with tmp.open("wb") as f:
            for chunk in r.iter_content(chunk_size=1 << 20):
                f.write(chunk)
    tmp.replace(dest)
    record(dest)
    return dest


def require_env(*names: str) -> dict[str, str]:
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise RuntimeError(f"Set environment variable(s) {', '.join(missing)} (never in the repo).")
    return {n: os.environ[n] for n in names}


def write_source_md(
    directory: Path,
    *,
    title: str,
    origin: str,
    licence: str,
    citation: str,
    units: str,
    datum: str,
    time_zone: str,
    notes: str = "",
) -> Path:
    """Write SOURCE.md: origin, retrieval date, licence, citation, units, datum, TZ (spec 4)."""
    retrieved = datetime.now(UTC).strftime("%Y-%m-%d")
    text = f"""# {title}

| Field | Value |
| --- | --- |
| Origin | {origin} |
| Retrieved | {retrieved} |
| Licence | {licence} |
| Citation | {citation} |
| Units | {units} |
| Vertical datum | {datum} |
| Time zone | {time_zone} |

{notes}
"""
    path = directory / "SOURCE.md"
    path.write_text(text)
    return path
