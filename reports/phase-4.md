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

## Open items

- D-Flow FM build or Deltares container (owner).
- VLIZ reply on the Zeeschelde bathymetry (owner).
- Tide-only boundary (FES) for Phase 5 calibration; the current boundary includes surge.
