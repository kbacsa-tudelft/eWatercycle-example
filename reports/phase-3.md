# Phase 3 report: eWaterCycle setup

Date: 2026-11-27 · Machine: personal computer (Fedora Linux 43, kernel 7.3.4, 8 cores, 23 GB RAM)

## What was done

- Python 3.12 venv; all packages pinned in `environment/requirements.lock` (316 packages).
- ESMF v8.9.1 built from source (no MPI, with NetCDF) and esmpy installed into the venv by
  `scripts/build_esmf.sh`; `ESMFMKFILE` is exported from `.venv/bin/activate`.
- eWaterCycle configuration written by `scripts/bootstrap.sh` to
  `~/.config/ewatercycle/ewatercycle.yaml` (container engine: docker).
- `scripts/check_ewatercycle.py` runs LeakyBucket through `setup -> initialize -> update loop ->
  get_value -> finalize` with a synthetic one-year daily forcing **fixture** (not project data).

## Versions

| Item | Version |
| --- | --- |
| Python | 3.12.16 |
| ewatercycle | 2.6.0 |
| ewatercycle-leakybucket | 0.0.2 |
| grpc4bmi / bmipy | 0.6.1 / 2.0.1 |
| ESMValTool / ESMValCore | 2.15.0 / 2.15.0 |
| ESMF / esmpy | v8.9.1 (source build) / 8.9.1 |
| Docker (client / server) | 29.10.1 / 29.10.1, runs without root |
| LeakyBucket image | `ghcr.io/ewatercycle/leakybucket-grpc4bmi@sha256:c6f66493c5f8924123cf2453ab305a9f04cbbc927718397f2f88d1838ef65cc0` |

## Acceptance checks

- [x] LeakyBucket run completes (364 daily steps) and `finalize()` stops its container
  (`docker ps` shows no leftover container).
- [x] Re-run in a clean shell (`env -i`, fresh activate) gives identical output:
  discharge SHA-256 `4ba14887305dc4e543d0fe438e0e6c872e93ff30f9a9cf3c0bcdfcf2a8f8c2b3` both times.
- [x] Same check on the high-performance VM (Ubuntu, 2026-12-01): `bootstrap.sh` completed, 364 steps,
  discharge SHA-256 identical to the PC (`4ba14887305dc4e543d0fe438e0e6c872e93ff30f9a9cf3c0bcdfcf2a8f8c2b3`);
  `docker ps` empty after `finalize()`. VM versions (Python, Docker, kernel) not yet recorded.

## Deviations from the spec

See `reports/decision_log.md` for the details. In short:

1. Python 3.12 instead of 3.11: ewatercycle 2.6.0 requires Python 3.12 or newer.
2. Spec section 6 says `import ewatercycle.models` works without ESMValCore. **This is false for
   ewatercycle 2.6.0**: the import chain `base/forcing.py -> esmvaltool -> esmf_regrid -> esmpy`
   is unconditional. ESMValTool is now installed with pip, and esmpy is built from source (owner
   decision).
3. `ddlpy` is published as `rws-ddlpy` (the import name is still `ddlpy`).
4. `paegan` (ewatercycle -> pyoos) only builds with setuptools<81; this is enforced through
   `environment/build-constraints.txt`.

## Open questions / next

- The VM needs `gcc-gfortran`, `cmake`, `netcdf-devel` and `netcdf-fortran-devel` (or the Debian
  equivalents) before running `bootstrap.sh`. cmake was missing on the first VM attempt (ESMF's
  bundled PIO); `build_esmf.sh` now checks all build tools before starting.
- The optional SFINCS plugin warm-up was skipped; the plugin source will be read directly as the
  template when Phase 4 starts.
