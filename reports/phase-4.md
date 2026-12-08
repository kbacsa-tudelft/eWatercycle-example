# Phase 4 report: model (SFINCS placeholder), eWaterCycle plugin

Date: 2026-12-01 · Machine: personal computer (Fedora Linux, 8 cores) · Status: **interim**.
SFINCS stands in for D-Flow FM until a Deltares build is available (decision log). The
bathymetry, domain, boundary points, observation points and validation code are model
independent and carry over to D-Flow FM.

## What was done

- **Bed level** (`zeeland.model.bathymetry`): 50 m RD New grid, m NAP. Priority vaklodingen
  (latest survey since 2000) > AHN > EMODnet converted LAT -> NAP with NLLAT2018 (sea cells
  only). Cells: vaklodingen 984,551, AHN 1,131,009, EMODnet 2,346,440, none 0. EMODnet minus
  vaklodingen in the overlap: median -0.2 m. Figure: `figures/phase4/bathymetry_merged.png`.
- **Domain** (`zeeland.model.domain`): 200 m cells, 103,038 active in one component, 748 open
  boundary cells on the west edge (Belgian coast to the NW corner) and north edge (to Goeree).
  Figure: `figures/phase4/domain_200m.png`.
- **Master v0.2.0**: `/boundary` moved onto the open boundary (16 points).
- **SFINCS case** (`zeeland.model.sfincs`): the domain grid as-is, boundary water levels from
  master `/boundary` (GTSM total water level, m NAP), observation points at all 9 validation
  gauges moved to the nearest active cell deeper than -3 m NAP, Manning 0.024, advection off.
- **eWaterCycle plugin** (`zeeland.plugin.sfincs.Sfincs`, entry point `ewatercycle.models`):
  `ContainerizedModel` on `ghcr.io/ewatercycle/sfincs-bmiserver@sha256:de779a73...`;
  `setup()` copies the case inputs and can move `tstart`/`tstop`.
- **Run** (`zeeland.model.sfincs_run`): exchange every 10 min of model time, water level at the
  gauge cells, provenance, `write_run`. Stored as `/runs/run_20261201_001`.

## Stage A result (run_20261201_001, 2019-03-02 to 2019-03-09, after 1 day spin-up)

| Gauge | Amplitude ratio | RMSE (m) | Bias (m) | Lag (min) |
| --- | --- | --- | --- | --- |
| Vlissingen | 1.08 | 0.19 | -0.03 | +10 |
| Westkapelle | 1.07 | 0.14 | -0.00 | +10 |
| Cadzand 2 | 1.03 | 0.18 | +0.01 | +10 |
| Terneuzen | 1.14 | 0.28 | -0.12 | 0 |
| Hansweert | 1.20 | 0.42 | -0.20 | 0 |
| Rilland, Bath | 1.23 | 0.59 | -0.26 | -20 |
| Roompotsluis buiten | 1.19 | 0.28 | +0.01 | +10 |
| Stavenisse | 1.38 | 0.55 | -0.03 | -30 |
| Brouwershavense Gat 2 | 1.29 | 0.28 | +0.03 | +10 |

Amplitude ratio = std(model) / std(observed). Figure: `figures/phase4/stage_a_timeseries.png`,
numbers: `figures/phase4/stage_a_stats.json`. Known causes of the larger errors: the Scheldt is
closed at Doel (no Zeeschelde bathymetry yet), the Oosterscheldekering is not represented, and
the roughness is uncalibrated.

## Acceptance checks

- [x] Stage A: run completes without instability; Vlissingen semidiurnal tide within 30% of the
  observed amplitude (ratio 1.08).
- [x] Stage C (SFINCS version, owner decision; tolerance 0.01 m instead of 1e-6 m, logged as a
  deviation): values read through eWaterCycle equal the model's own `sfincs_his.nc` to 6 mm
  max (median 0), and `finalize()` stops the container.
  The spec's 1e-6 m check against a standalone run is not possible: the standalone
  `deltares/sfincs-cpu` v2.0.2 image is a different build and differs by up to 1.66 m.
- [x] Run written to `/runs/run_20261201_001` with image digest, git commit, input hashes,
  forcing window, roughness and master version; `data/master.dvc` updated.
- [ ] Stage B (D-Flow FM BMI: `zbndz` override, gates) — needs D-Flow FM.
- [ ] Discharge boundary, meteo, Oosterscheldekering gates — not in the SFINCS case.

## Findings about the SFINCS BMI image

- `get_value_at_indices` crashes the server (exit 139). The run reads the full `zs` field
  (~0.8 MB) every 10 min instead.
- `get_end_time()` returns garbage after the first `update()`; eWaterCycle's memoised client
  hides this, direct grpc4bmi use does not.
- One `update()` is one internal step (~4.2 s); an 8-day run takes ~13 min on 8 cores.

## Environment note

A Fedora update (2026-12-01) replaced `libnetcdf.so.19` with `.so.22` and broke the ESMF build
(eWaterCycle failed to import). Fixed by rebuilding with `scripts/build_esmf.sh`; the old build
is at `~/.local/esmf-8.9.1.netcdf19-broken`. The VM needs the same rebuild after such an update.

## D-Flow FM build (in progress, 2026-12-08)

Own image built from Deltares/Delft3D source (decision log 2026-12-08). Nothing has run with D-Flow
FM yet: the build itself runs on the VM.

- `scripts/build_dflowfm_image.sh` builds four images, each on the previous one. Logs, timings,
  image sizes and the image id go to `~/delft3d-src/logs-<tag>-<time>/build_info.txt`.
  1. `localhost/buildtools:oneapi-2024`: Intel oneAPI 2024 compilers, CMake, Conan, on
     `almalinux:8`.
  2. `localhost/third-party-libs:oneapi-2024-ifx-Release`: HDF5, NetCDF, METIS, ESMF and others.
  3. `localhost/delft3d-dflowfm:DIMRset_2027.01`: Delft3D at the release tag (commit
     c77c3eb1), configuration `dflowfm`, Conan dependencies built from Deltares' recipes.
  4. `localhost/dflowfm-grpc4bmi:DIMRset_2027.01`: ours (`environment/Dockerfile.dflowfm`). It
     adds Python 3.12, grpc4bmi 0.6.1 and bmipy 2.0.1 (pinned by `requirements.lock`), plus the
     adapter. The entrypoint is the grpc4bmi server on port 50051.
  Standalone runs use `--entrypoint dflowfm`.
- `src/zeeland/bmi/dflowfm_bmi.py`: BMI 2.0 adapter on `libdflowfm.so`. Tested against a fake
  library (`tests/test_dflowfm_bmi.py`, 7 tests).
- `scripts/dflowfm_box.py check <image>`: a 10 x 3 km box with a 1 m sine boundary, run for 2
  days, standalone and through grpc4bmi. Pass: `s1` agrees to 1e-6 m at 3 observation points,
  `zbndz` can be set and read back, and no container is left behind.
- Checked on the PC without D-Flow FM: the image's Python layer builds on Alma 8 with an empty
  stand-in `/delft3d`, and the grpc4bmi server in it answers a client. The box case is written
  by HYDROLIB-core (120 cells).

First VM build (2026-12-08): buildtools 587 s, third-party-libs 953 s. In step 3, the Conan
dependencies, `dflowfm-cli` and `libdflowfm.so` all compiled (about 945 s). The step then failed
on the unit-test target `test_dflowfm_kernel_gtest`. That target copies the Windows file
`msvcr100.dll`, which Deltares' own `.dockerignore` keeps out of the build context: a bug in the
release's Docker build path, not a compile error. Fixed in the script: `doc/delft3d.Dockerfile`
now gets its own ignore file without the `*.dll` rule.

Second VM build (2026-12-08): all four images built (step 3 reused the cache, 40 s). The final
check found `libirc.so` (Intel compiler runtime) missing: Deltares' install does not bundle it.
Fixed in `Dockerfile.dflowfm`: a `bundle` stage on the third-party-libs image runs `ldd` over
/delft3d and copies every library that resolves under /opt or /usr/local into /delft3d/lib.
The stage was tested with stand-in images on the PC.

Third VM build (2026-12-08): passed. The bundle stage copied the Intel runtime, and the
checks found no missing libraries.

**Smoke test passed** (`scripts/dflowfm_box.py check localhost/dflowfm-grpc4bmi:DIMRset_2027.01`,
VM, 2026-12-08):
- Standalone `dflowfm` ran the 2-day box case in 1.2 s (2,915 time steps, average 59 s, OpenMP
  with 4 threads). Initialisation was clean: 120 cells, 6 open boundary cells, 3 observation
  points.
- BMI against standalone: max |difference| = **0.000 m** over 288 his times at 3 points. That is
  the spec's 1e-6 m (Stage C), from the same binary in the same image.
- `zbndz` has 6 values (one per boundary cell); set to 1.0 and read back: OK. Whether a set
  value survives the model's own boundary update is still the Stage B test.
- No container left after `finalize()`.
- Notes:
  - The library reports its version as `1.2.184.Unknown` (no version info in a build from a
    shallow clone). Provenance must take the tag and commit from the image labels instead.
  - HYDROLIB-core 1.6.1 writes some keywords that D-Flow FM 2027.01 calls deprecated or
    unknown (warnings only).

**Published** (2026-12-08): the owner pushed the VM image to the organization's GHCR as
`ghcr.io/tud-floodrisk/dflowfm-grpc4bmi:DIMRset_2027.01`, digest
`sha256:4c243411a4578f94c9e670285682f45d033a882e1d3d106d9c09e7033ae1fa0d` (775 MB, private
package). It is pinned in `environment/dflowfm.image`, and `bootstrap.sh` pulls it.
- Pulled on the PC (Fedora); the smoke test passed with the same results as on the VM: 0.000 m,
  2.13 m range, `zbndz` OK, no container left.
- This image was built before commit a7c54ab, so its component name is still "D-Flow FM
  Deltares, D-Flow FM1.2.184.Unknown". This is cosmetic only; it is fixed at the next rebuild.

To do: Stage A (Zeeland grid and `.mdu`), Stage B and the eWaterCycle plugin.

## Open items

- D-Flow FM: Stage A (Zeeland model), Stage B (`zbndz` override), Stage C (plugin).
- VLIZ reply on the Zeeschelde bathymetry (owner).
- Tide-only boundary (FES) for Phase 5 calibration; the current boundary includes surge.
