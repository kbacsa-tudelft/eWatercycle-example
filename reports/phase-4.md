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

## D-Flow FM build (2026-12-08)

Own image built from Deltares/Delft3D source on the VM (decision log 2026-12-08).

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

## D-Flow FM Stage A (2026-12-08)

**Grid** (`zeeland.model.mesh`, settings in `config.yaml` `dflowfm.mesh`):
- Method:
  - 1600 m rectangular base mesh, with its west and north edges on the open boundary;
  - estuary box (x 20 to 95 km, y 362 to 418 km) refined to at least 200 m;
  - wave-Courant refinement on the 200 m domain bed level (60 s, smallest cell 100 m);
  - cut to the cells whose centre lies on an active 200 m domain cell.
- **62,638 cells** (51,548 quadrilaterals, 11,090 triangles at transitions; spec under 200,000).
  Cell size: 10th percentile 100 m, median 200 m, 90th 400 m, 99th 800 m. 22 s to build.
- Bed level: bilinear from the 50 m merged bed level at the nodes, `BedlevType = 3`. Source by
  cell centre: vaklodingen 91.7%, EMODnet 7.3%, AHN 0.9%.
- Figure: `figures/phase4/mesh.png`.
- Problems met along the way:
  - MeshKernel's polygon deletion took 12 min for the islands. The cut is now done on the face
    list in Python.
  - The first grid failed D-Flow FM's "network is not orthogonal" check. Small land pockets
    enclosed by water had been merged into 5- and 6-sided cells. Pockets of up to 4 cells are
    now kept as dry cells, and MeshKernel finds no non-orthogonal edges.

**Case** (`zeeland.model.dflowfm`, settings `dflowfm.case`):
- Sea boundary: the 16 master `/boundary` points (GTSM total water level, m NAP) as time series,
  snapped onto the open edges. The first and last points are stretched to the ends of the open
  boundary (y 362 km, x 60 km). This opens 248 boundary cells.
- Scheldt: discharge (Schelle, daily) as a lateral inflow at Doel, the end of the grid.
- The 9 validation gauges on the nearest cell deeper than -3 m NAP.
- Manning 0.024, CFL 0.7, `dtMax` 60 s, his output every 10 min, map output every 30 min.
- Not yet included:
  - The Oosterscheldekering gates: `structures.yaml` has sill levels and gate counts but no
    coordinates of the three openings.
  - ERA5 meteo: the regridding code is on the unmerged Phase 5 branch.

**Run** (`runs/dflowfm_stageA`, 2019-03-01 to 2019-03-09, image `sha256:4c243411...`, PC, 6
OpenMP threads):
- Stable: 22,603 time steps, average 30.6 s, 16 setbacks, 39 min.
- The time step was mostly limited by a few 100 m cells near Saeftinghe (74.3, 374.1 km), near
  the Kreekrak (73.1, 390.2 km) and in the inner Eastern Scheldt (70.0, 410.7 km).
- The map file was 4 GB. Map output is now single precision without edge velocities, fluxes,
  viscosity and friction, for the next runs.

**Result** (after 1 day of spin-up, 2019-03-02 to 2019-03-09). Figure:
`figures/phase4/stage_a_dflowfm_timeseries.png`.

| Gauge | Amplitude ratio | RMSE (m) | Bias (m) | Lag (min) | SFINCS ratio / RMSE |
| --- | --- | --- | --- | --- | --- |
| Vlissingen | 1.09 | 0.20 | +0.00 | +10 | 1.08 / 0.19 |
| Terneuzen | 1.12 | 0.23 | -0.05 | 0 | 1.14 / 0.28 |
| Hansweert | 1.15 | 0.31 | -0.12 | 0 | 1.20 / 0.42 |
| Bath | 1.17 | 0.40 | -0.14 | -10 | 1.23 / 0.59 |
| Roompot Buiten | 1.15 | 0.22 | +0.04 | +10 | 1.19 / 0.28 |
| Stavenisse | 1.30 | 0.43 | +0.04 | -30 | 1.38 / 0.55 |
| Cadzand | 1.05 | 0.19 | +0.05 | +10 | 1.03 / 0.18 |
| Westkapelle | 1.09 | 0.15 | +0.02 | 0 | 1.07 / 0.14 |
| Brouwershavensche Gat | 1.23 | 0.24 | +0.07 | +10 | 1.29 / 0.28 |

**Stage A acceptance: pass.** The run is stable, and Vlissingen's amplitude ratio is 1.09
(criterion: within about 30%).
- The tide is too large everywhere (ratio 1.05 to 1.30), mostly through low waters that are too
  low. The likely causes:
  - Manning 0.024 is too smooth;
  - the open barrier: Stavenisse is worst, and the Oosterscheldekering is missing.
- Phase 5 calibration covers both.
- D-Flow FM is better than SFINCS at the inner Western Scheldt gauges (Bath RMSE 0.40 against
  0.59 m) and in the Eastern Scheldt.

## Open items

- D-Flow FM Stage A follow-ups:
  - Oosterscheldekering gates: coordinates of the three openings needed.
  - ERA5 meteo: after the Phase 5 merge.
- D-Flow FM: Stage B (`zbndz` override), Stage C (plugin).
- VLIZ reply on the Zeeschelde bathymetry (owner).
- Tide-only boundary (FES) for Phase 5 calibration; the current boundary includes surge.
