# Phase 4 report: model (SFINCS placeholder), eWaterCycle plugin

Date: 2026-12-01, D-Flow FM sections 2026-12-08 to 2026-12-10, open items updated 2026-12-23 ·
Machine: personal computer (Fedora Linux, 8 cores) · Status: **interim**. The first sections
describe SFINCS, which stood in for D-Flow FM until a Deltares build was available (decision
log). From "D-Flow FM build" on, the report covers D-Flow FM (built 2026-12-08, Stages A-C
passed); all Phase 5 and 6 work since 2026-12-10 uses D-Flow FM. The bathymetry, domain,
boundary points, observation points and validation code are model independent and are shared
by both models.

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

## D-Flow FM Stage A (2026-12-08, updated 2026-12-09)

**Grid** (`zeeland.model.mesh`, settings in `config.yaml` `dflowfm.mesh`):
- Method:
  - 1600 m rectangular base mesh, with its west and north edges on the open boundary;
  - estuary box (x 20 to 95 km, y 362 to 418 km) refined to at least 200 m;
  - wave-Courant refinement on the 200 m domain bed level (60 s, smallest cell 100 m);
  - cut to the cells whose centre lies on an active 200 m domain cell.
- **53,814 cells**, triangles and quadrilaterals only, no non-orthogonal edges (spec: under
  200,000). Cell size: 10th percentile 100 m, median 200 m, 90th 400 m, 99th 800 m. 22 s to
  build. (62,638 cells before the domain fix below.)
- Bed level: bilinear from the 50 m merged bed level at the nodes, `BedlevType = 3`.
- Figure: `figures/phase4/mesh.png`.
- Problems met along the way:
  - MeshKernel's polygon deletion took 12 min for the islands. The cut is now done on the face
    list in Python.
  - The first grid failed D-Flow FM's "network is not orthogonal" check. Small land pockets
    enclosed by water had been merged into 5- and 6-sided cells. Pockets of up to 4 cells are
    now kept as dry cells.

**Domain fix: closed basins** (2026-12-09, decision log). The first D-Flow FM GIF showed the
Grevelingen with a tide around a mean of +1.08 m NAP; the real lake is closed and about -0.2 m.
- Cause: the Grevelingen, the Volkerak and the Markiezaatsmeer were in the domain since Phase 4
  (SFINCS too). Vaklodingen covers the closure dams and smooths them to +2 to +3 m NAP, under
  the +4 m threshold of the flood fill. In D-Flow FM, spring tides spilled over the smoothed
  Brouwersdam.
- Fix (`zeeland.model.domain`, config `domain.crests`): a 50 m cell is land when any 5 m AHN
  value in it is above +4 m NAP. Across the Brouwersdam AHN gives +10.7 and +11.6 m. The
  Oosterscheldekering openings are exempt.
- Domain 103,038 -> 97,871 active 200 m cells. Removed: Grevelingen + Volkerak 141.5 km2,
  Markiezaatsmeer / Zoommeer 20.4 km2, the canal by Tholen 4.1 km2, and about 10 small harbour
  basins behind narrow quay entrances (0.5-2.3 km2 each). Every gauge still lies within 253 m of
  an active cell. The old domain is kept as `data/model/domain/domain_200m_before_crests.nc`.

**Oosterscheldekering** (2026-12-09, `zeeland.ingest.osm_barrier`, `dflowfm.barrier()`):
- The first grid had no barrier: the dam sections were shallow wet cells, so the tide flowed
  around the openings.
- Positions from OpenStreetMap: all 62 gates (Hammen 15, Schaar van Roggenplaat 16, Roompot 31,
  matching `structures.yaml`) and the barrier axis (the N57 road, land to land, 10.4 km).
- Thin dams along the axis outside the three openings; one `gate` structure per opening:
  - flow width = gates x 39.5 m: 592.5, 632 and 1224.5 m;
  - sill -7.17 m NAP for all openings (gross area 17,550 m2 / 2,449 m; per-opening sills are not
    published);
  - open: lower edge at the upper beam bottom (+0.8 m NAP Hammen, +1.0 m NAP others).
- Rijkswaterstaat's `oosterschelde-dflowfm2d-v2024` schematisation (62 general structures) is to
  replace this later (owner).

**Case** (`zeeland.model.dflowfm`, settings `dflowfm.case`):
- Sea boundary: the 16 master `/boundary` points (GTSM total water level, m NAP) as time series,
  snapped onto the open edges and stretched to the ends of the open boundary (y 362 km, x 60 km).
- Scheldt: discharge (Schelle, daily) as a lateral inflow at Doel, the end of the grid.
- The 9 validation gauges on the nearest cell deeper than -3 m NAP.
- Manning 0.024, CFL 0.7, `dtMax` 60 s, his output every 10 min, map output every 30 min (single
  precision, without edge velocities, fluxes, viscosity and friction: the full default set was 4
  GB for 8 days).
- ERA5 meteo (`meteo=True`, storm runs): wind and pressure from master `/meteo` on the 10 km RD
  grid as `meteo.nc` (`airpressure_windx_windy`), default Smith & Banke wind drag, `PavBnd` off.
  Checked on Ciara 2020-02-07..11 (decision log 2026-12-21).

**Runs** (2019-03-01 to 2019-03-09, image `sha256:4c243411...`, PC, 6 OpenMP threads):
- `runs/dflowfm_stageA`: first grid, no barrier. 22,603 steps, average 30.6 s, 16 setbacks,
  39 min.
- `runs/dflowfm_stageA_v2`: closed basins and barrier. 20,704 steps, average 33.4 s, 22 setbacks,
  28 min. The time step is mostly limited by a few 100 m cells near Saeftinghe and the Kreekrak.

**Result** (after 1 day of spin-up, 2019-03-02 to 2019-03-09). Figure:
`figures/phase4/stage_a_dflowfm_timeseries.png` (v2). Animation (not committed):
`figures/phase4/dflowfm_stageA_v2_water_level.gif`, 7-8 March, every 30 min, 1.07 MB
(`python -m zeeland.analysis.dflowfm_gif runs/dflowfm_stageA_v2`).

| Gauge | v2: ratio | v2: RMSE (m) | v2: lag (min) | first run: ratio / RMSE | SFINCS: ratio / RMSE |
| --- | --- | --- | --- | --- | --- |
| Vlissingen | 1.09 | 0.19 | +10 | 1.09 / 0.20 | 1.08 / 0.19 |
| Terneuzen | 1.11 | 0.22 | 0 | 1.12 / 0.23 | 1.14 / 0.28 |
| Hansweert | 1.15 | 0.30 | 0 | 1.15 / 0.31 | 1.20 / 0.42 |
| Bath | 1.16 | 0.40 | -10 | 1.17 / 0.40 | 1.23 / 0.59 |
| Roompot Buiten | 1.15 | 0.20 | 0 | 1.15 / 0.22 | 1.19 / 0.28 |
| Stavenisse | 1.22 | 0.29 | -10 | 1.30 / 0.43 | 1.38 / 0.55 |
| Cadzand | 1.06 | 0.18 | +10 | 1.05 / 0.19 | 1.03 / 0.18 |
| Westkapelle | 1.09 | 0.15 | 0 | 1.09 / 0.15 | 1.07 / 0.14 |
| Brouwershavensche Gat | 1.23 | 0.24 | +10 | 1.23 / 0.24 | 1.29 / 0.28 |

**Stage A acceptance: pass.** The run is stable, and Vlissingen's amplitude ratio is 1.09
(criterion: within about 30%).
- The barrier and the closed basins mainly improve the Eastern Scheldt: Stavenisse RMSE 0.43 ->
  0.29 m, lag -30 -> -10 min. Other gauges hardly change.
- The tide is still too large everywhere (ratio 1.06 to 1.23), mostly through low waters that
  are too low. Manning 0.024 is probably too smooth; this is for the Phase 5 calibration.
- Brouwershavensche Gat (1.23) did not change with the Grevelingen fix, so its excess comes from
  elsewhere (outer delta, boundary).

## D-Flow FM Stage B: setting the boundary and the barrier through BMI (2026-12-10)

Script `scripts/dflowfm_stage_b.py`: 2019-03-01 + 1.25 days, tests from +24 h for 6 h, image
`sha256:0b3af9c1...` (patched adapter, below).
Output: `figures/phase4/stage_b.json`, `stage_b.png`, boundary map
`model/dflowfm/boundary_map.json`.

| Test | Result | Pass |
| --- | --- | --- |
| T0: BMI run vs standalone run, his water levels before the override | max diff 1.4e-14 m | yes |
| T1: set `zbndz` = 1.0 m, sea boundary from `sea.bc` | cells next to the boundary 2.14 m off 1.0 m | no |
| T2: as T1, `sea.bc` a constant series | 1.00 m off | no |
| T3: as T1, `forcingFile = REALTIME` | 1.1 mm off | yes |
| Order: `zbndz` set to a ramp by index | boundary cells `ndxi..ndx` equal the ramp (max diff 2e-16, corr 1.0) | yes |
| T3 live spin-up vs `.bc` run (gauges, 6-24 h) | RMSE 7.4 mm, max 3.3 cm | |
| T4: Roompot closed through BMI (`generalstructures/osk_roompot/GateLowerEdgeLevel` = sill) | mean absolute Q closed / open = 0.00 (first run, before the fixes below: 1.00) | yes |

Findings:
- D-Flow FM's EC module rewrites `zbndz` from the boundary file at every computational step,
  before the flow solve, so a value set through BMI between exchanges is lost (T1, T2). With
  `forcingFile = REALTIME` in the `.ext` file D-Flow FM leaves `zbndz` alone (T3). `zbndz` is
  then -999 until it is first set, so it must be set before the first update.
- `zbndz` has 248 values, one per boundary link, in the same order as the boundary ghost cells
  `ndxi..ndx` of `s1`; their positions (`xz`, `yz`) give the weights on `sea.pli`.
- Gates: a `type = gate` structure is converted to a general structure inside D-Flow FM, and
  `gates/<id>/...` does not reach it. The barrier is therefore written as `generalStructure`
  with the values D-Flow FM gives a converted gate (approach widths 1e10, levels -1e10).
  Gate vs general structure: 0.2 mm at the gauges, 8 m3/s at the Roompot.
- `generalstructures/<id>/GateLowerEdgeLevel`: D-Flow FM's `set_compound_field` (DIMRset_2027.01,
  `unstruc_bmi.F90`) does not store the value for structures in the network: it only
  reassigns a local pointer (`fieldptr = xptr`). The first Stage B run therefore showed no
  effect (closed/open discharge ratio 1.00). The getter returns a pointer to the real field, so
  the adapter now writes through that pointer (`DflowfmBmi.set_value`). D-Flow FM itself is
  unchanged.
- A closed gate must reach the top of the beam: with a 4.8 m gate lowered onto the sill
  (-7.17 m NAP) the water flowed over its top (-2.4 m NAP) and the Roompot still passed 40% of
  its discharge. The gate height is now top of beam - sill (12.97 m, Hammen 12.77 m), so a
  closed opening is shut up to +5.8 m NAP. In the open state this changes nothing below that
  level (probe: open-period discharge identical within 2e-10 m3/s).

Image: the adapter fix is a patch layer on the pinned image
(`environment/Dockerfile.dflowfm-patch`, same engine). Until it is pushed to GHCR,
`environment/dflowfm.image` holds the local image id `sha256:0b3af9c1...`; other machines
cannot pull it.

## D-Flow FM Stage C: eWaterCycle plugin (2026-12-10)

Plugin `zeeland.plugin.dflowfm.DflowFM` (entry point `DflowFM`, `ContainerizedModel`): copies the
case, sets `tStart`/`tStop` from the eWaterCycle times, runs the pinned image with an optional
cpuset, removes the container in `finalize`. Run loop `zeeland.model.dflowfm_run.run`: exchange
every 600 s, live sea boundary (`BoundaryFeed`: master `/boundary` series interpolated in time
and along `sea.pli`, at the middle of each substep), optional barrier control
(`BarrierControl`), gauge water levels with `get_value_at_indices("s1")`.

Script `scripts/dflowfm_stage_c.py`, 2019-03-01 + 8 days, image `sha256:4c243411...` (the
adapter fix does not touch these paths), `figures/phase4/stage_c.json`:

| Check | Result |
| --- | --- |
| eWaterCycle (`.bc` boundary) vs standalone, his water levels | max 9.4e-11 m: **pass** (1e-6 m) |
| eWaterCycle samples vs the run's own `zeeland_his.nc` | 0.0 m |
| container stopped after `finalize` | yes |
| live boundary, 1 value per 600 s exchange, vs `.bc` (after day 1) | RMSE 10.7 mm, max 7.2 cm |
| live boundary, 5 substeps of 120 s, vs `.bc` | RMSE 6.7 mm, max 2.6 cm |
| wall clock, 8 days, 4 OpenMP threads (two runs side by side) | `.bc` 42 min, live 53-54 min |

**Stage C acceptance: pass.** Phase 5 runs use the live boundary with 5 substeps: same cost as
1 substep, and the largest error (Westkapelle, Cadzand, Brouwershavensche Gat with 1 substep)
falls from 7 to 2.6 cm. The remaining difference to the `.bc` run is the different time
interpolation (the `.bc` file is linear between 10-min values at the master points too, but
D-Flow FM interpolates every computational step).

## Known limitations

- **Closure dams are impermeable** (owner caveat, decision log 2026-12-09). Every crest above
  +4 m NAP in AHN is land, so the Brouwersdam, Philipsdam, Oesterdam and the other closure dams
  can never be overtopped or breached in this model. This holds for tide and storm runs (2018-2023
  peaks about +3 m NAP at Roompot Buiten). It does NOT hold for catastrophic flood scenarios:
  those need the basins behind the dams in the grid and the dams as D-Flow FM fixed weirs (crest
  levels) or dam breaks, or a Rijkswaterstaat schematisation.
- The Oosterscheldekering is schematic: OSM positions, one gate per opening, the same derived sill
  level for all three openings. With it the Stavenisse M2 phase is about 13° early (Phase 5), and
  the closure rule (perfect forecast, 3 h ahead) closes about 2 h before the real barrier.
- Small harbour basins with entrances under about 50 m are left out.

## Open items

- D-Flow FM Stage A follow-ups:
  - ~~ERA5 meteo~~: done 2026-12-21 (decision log).
  - Rijkswaterstaat Oosterschelde D-Flow FM 2D v2024 schematisation for the barrier (owner request
    via the IPLO servicedesk).
  - Saeftinghe: water trapped in low marsh ground at low tide (also noted in Phase 6).
- The Phase 5 SFINCS runs used the old domain with the closed basins (decision log 2026-12-09).
- Push the patched D-Flow FM image to GHCR and pin its digest in `environment/dflowfm.image`
  (owner; until then the pin is a local image id).
- VLIZ reply on the Zeeschelde bathymetry (owner).
- ~~Tide-only boundary (FES) for Phase 5 calibration~~: done (`tide` boundary kind, FES2022
  default since 2026-12-23).
