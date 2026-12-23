"""Spec section 9 acceptance check: the dashboard opens from disk with the network off and
without console errors.

Loads every dashboard page (index.html#<page>) and the map (map.html) in headless Chrome or
Chromium from file://, with all network traffic sent to a closed local port (so nothing can be
fetched), collects the browser console and writes a screenshot per page.

Usage: python scripts/check_dashboard_offline.py [--chrome PATH] [--out DIR]
Chrome is taken from --chrome, $CHROME, google-chrome/chromium on PATH, or the Playwright cache
(~/.cache/ms-playwright/chromium-*/chrome-linux64/chrome). Exit code 1 if any page logs an
error. Expected and not counted as errors: the map's basemap tiles (PDOK) cannot load offline.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
DASHBOARD = REPO / "reports" / "dashboard"
PAGES = ["overview", "setup", "data", "stations", "constituents", "skill", "fields", "provenance"]
CONSOLE = re.compile(r'INFO:CONSOLE[^\]]*\] "(?P<msg>.*)", source: (?P<src>\S*)')
TILES = re.compile(r"pdok\.nl|tile\.openstreetmap|ERR_PROXY_CONNECTION_FAILED")
ERROR = re.compile(r"error|uncaught|failed|not defined|cannot|undefined is not", re.I)


def find_chrome(given: str | None) -> str:
    for cand in (given, os.environ.get("CHROME"), shutil.which("google-chrome"),
                 shutil.which("chromium"), shutil.which("chromium-browser")):  # fmt: skip
        if cand and Path(cand).exists():
            return cand
    cache = sorted(Path.home().glob(".cache/ms-playwright/chromium-*/chrome-linux64/chrome"))
    if cache:
        return str(cache[-1])
    raise SystemExit("no Chrome/Chromium found: pass --chrome or set $CHROME")


def load(chrome: str, url: str, shot: Path, profile: Path) -> list[tuple[str, str]]:
    """Console messages (message, source) of one page load, network blocked."""
    cmd = [
        chrome, "--headless=new", "--no-first-run", f"--user-data-dir={profile}",
        "--proxy-server=127.0.0.1:9", "--proxy-bypass-list=<-loopback>",
        "--enable-logging=stderr", "--v=0", "--virtual-time-budget=10000",
        "--window-size=1400,1000", f"--screenshot={shot}", url,
    ]  # fmt: skip
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    return [(m["msg"], m["src"]) for m in map(CONSOLE.search, res.stderr.splitlines()) if m]


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--chrome")
    p.add_argument("--out", type=Path, default=REPO / "reports" / "figures" / "dashboard_check")
    a = p.parse_args()
    chrome = find_chrome(a.chrome)
    version = subprocess.run([chrome, "--version"], capture_output=True, text=True).stdout.strip()
    a.out.mkdir(parents=True, exist_ok=True)
    targets = [(page, f"index.html#{page}") for page in PAGES] + [("map", "map.html")]
    errors, lines = 0, []
    with tempfile.TemporaryDirectory() as profile:
        for name, rel in targets:
            page, _, anchor = rel.partition("#")
            url = (DASHBOARD / page).as_uri() + (f"#{anchor}" if anchor else "")
            msgs = load(chrome, url, a.out / f"{name}.png", Path(profile))
            bad = [m for m in msgs if ERROR.search(m[0]) and not TILES.search(" ".join(m))]
            tiles = sum(bool(TILES.search(" ".join(m))) for m in msgs)
            errors += len(bad)
            lines.append(f"| {name} | {len(msgs)} | {len(bad)} | {tiles} |")
            for msg, src in bad:
                lines.append(f"|  | `{msg[:150]}` ({Path(src).name}) | | |")
    report = (
        f"# Dashboard offline check\n\n{version}, headless, pages opened from file:// with all "
        "network traffic blocked (proxy to a closed local port). Screenshots next to this file.\n\n"
        "| Page | Console messages | Errors | Basemap tile requests (expected offline) |\n"
        "| --- | --- | --- | --- |\n" + "\n".join(lines) + f"\n\nTotal errors: {errors}\n"
    )
    (a.out / "README.md").write_text(report)
    print(report)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
