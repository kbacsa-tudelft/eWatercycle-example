"""FES tide model ocean-tide elevations (extrapolated) from the AVISO SFTP server, as delivered.

Needs AVISO_USER and AVISO_PASSWORD in the environment and a validated AVISO account with the
"FES (Finite Element Solution - Oceanic Tides Heights)" product.

Folder names are from the AVISO FES page (checked 2026-11-30). The SFTP port (2221) and the root
`/auxiliary/tide_model` are NOT confirmed: run with --list first and adjust if needed.

Usage:
  python -m zeeland.ingest.fes --version fes2014 --list   # list remote files only
  python -m zeeland.ingest.fes --version fes2014          # download
"""

import argparse
import asyncio
import logging
import posixpath
from pathlib import Path

import asyncssh

from zeeland.ingest.common import is_current, record, require_env, source_dir, write_source_md

log = logging.getLogger(__name__)

SOURCE = "fes"
HOST = "ftp-access.aviso.altimetry.fr"
PORT = 2221
ROOT = "/auxiliary/tide_model"
FOLDERS = {
    "fes2014": "fes2014_elevations_and_load/fes2014b_elevations_extrapolated",
    "fes2022": "fes2022b/ocean_tide_extrapolated",
}
CITATIONS = {
    "fes2014": "FES2014 was produced by Noveltis, Legos and CLS and distributed by Aviso+, with "
    "support from Cnes (https://www.aviso.altimetry.fr/)",
    "fes2022": "CNES (2024): FES2022 (Finite Element Solution) Ocean Tide (Version 2022). "
    "DOI: 10.24400/527896/A01-2024.004",
}


async def _walk(sftp: asyncssh.SFTPClient, path: str) -> list[str]:
    files = []
    for entry in await sftp.readdir(path):
        if entry.filename in (".", ".."):
            continue
        full = posixpath.join(path, entry.filename)
        if entry.attrs.type == asyncssh.FILEXFER_TYPE_DIRECTORY:
            files += await _walk(sftp, full)
        else:
            files.append(full)
    return sorted(files)


# Download order: the main constituents first, so a partial download is already useful for
# comparing amplitudes; the model only uses a complete set (see tide.boundary_constituents).
PRIORITY = ["m2", "s2", "n2", "k2", "k1", "o1", "p1", "q1", "m4", "ms4", "mn4", "2n2", "mu2",
            "nu2", "l2", "t2"]  # fmt: skip
BLOCK = 262_144  # SFTP read size and requests in flight: about 3.5x the asyncssh defaults here
REQUESTS = 64


def _priority(path: str) -> tuple:
    name = posixpath.basename(path).split("_")[0].lower()
    return (PRIORITY.index(name) if name in PRIORITY else len(PRIORITY), path)


async def _run(
    version: str, root: str, list_only: bool, out: Path, cred: dict[str, str]
) -> list[str]:
    remote = posixpath.join(root, FOLDERS[version])
    async with asyncssh.connect(
        HOST,
        port=PORT,
        username=cred["AVISO_USER"],
        password=cred["AVISO_PASSWORD"],
        known_hosts=None,
    ) as conn:
        async with conn.start_sftp_client() as sftp:
            files = sorted(await _walk(sftp, remote), key=_priority)
            if list_only:
                return files
            for f in files:
                local = out / version / posixpath.relpath(f, remote)
                if is_current(local):
                    log.info("skip %s (unchanged)", local.name)
                    continue
                local.parent.mkdir(parents=True, exist_ok=True)
                await sftp.get(f, str(local), block_size=BLOCK, max_requests=REQUESTS)
                record(local)
                log.info("wrote %s", local.relative_to(out))
            return files


def ingest(version: str, root: str = ROOT, list_only: bool = False) -> list[str]:
    cred = require_env("AVISO_USER", "AVISO_PASSWORD")
    out = source_dir(SOURCE)
    files = asyncio.run(_run(version, root, list_only, out, cred))
    if not list_only:
        write_source_md(
            out / version,
            title=f"{version.upper()} ocean tide elevations (extrapolated)",
            origin=f"AVISO+ SFTP {HOST}:{PORT}{posixpath.join(root, FOLDERS[version])}",
            licence="AVISO licence (License_Aviso.pdf): available for all uses; check "
            "redistribution terms before sharing derived data",
            citation=CITATIONS[version],
            units="amplitude cm, phase degrees (verified in file attributes)",
            datum="Tidal elevation relative to mean sea level (no datum offset)",
            time_zone="Phases referenced to UTC / Greenwich",
            notes="Global 1/16 degree grid (lon 0-360), xz-compressed as delivered and verified "
            "against the AVISO .sha256sum; FES2014 contains 34 constituents (2n2 ... t2, incl. "
            "sa, ssa, m4, ms4, mn4). Cut to the North Sea in Phase 2. Ocean tide only (no load "
            "tide, no currents).",
        )
    return files


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", choices=sorted(FOLDERS), required=True)
    parser.add_argument("--root", default=ROOT)
    parser.add_argument("--list", action="store_true", help="list remote files, download nothing")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    logging.getLogger("asyncssh").setLevel(logging.WARNING)  # its INFO lines include the login
    files = ingest(args.version, args.root, args.list)
    if args.list:
        print("\n".join(files) or "(no files: check root path or product access)")


if __name__ == "__main__":
    main()
