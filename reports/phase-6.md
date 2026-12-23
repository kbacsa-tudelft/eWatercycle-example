# Phase 6 report: figures, map and dashboard

Date: 2026-12-03, D-Flow FM update 2026-12-23 · Machine: personal computer (Fedora Linux, 8
cores) · Status: **interim**. Up to 2026-12-03 the model results were from SFINCS, the stand-in
for D-Flow FM; the D-Flow FM update (section "D-Flow FM update" below) adds the D-Flow FM setup
figure, D-Flow FM field runs and animations, and the offline browser check. Since the D-Flow FM
validation and storm runs were stored (2026-12-23), the dashboard defaults to D-Flow FM, and the storm
figures and storm table show D-Flow FM. Storm figures and animations cover the three Phase 5
events (Ciara, Corrie, Pia).

## What was done

All outputs regenerate with one command from the master dataset (v0.2.0) and the run folders:

```bash
python -m zeeland.analysis.dashboard --regenerate [--single-file]   # about 13 min on the PC (2026-12-23)
```

- **Figures** (`zeeland.analysis.figures`). One function per figure, taking a `run_id`.
  - `--run <run_id>` writes `reports/figures/<run_id>/`: time series per gauge (spring-neap
    and peak window, PNG and SVG), constituents, skill table (CSV and Markdown), skill map,
    setup figure and `captions.md`.
  - `--compare <run_id> ...` writes `reports/figures/compare_<a>_vs_<b>/`: M2 error plot and
    a table against the spec section 8 targets.
  - `--fields runs/<run_id>` writes `field_<moment>.png`: water level and depth-averaged
    velocity at high water, low water, peak flood and peak ebb at Vlissingen.
- **Input data figures** (`zeeland.analysis.inputs`, `reports/figures/inputs/`, dashboard
  page "Data"), each with a caption in `captions.md`:
  - bathymetry source per cell and vaklodingen survey year;
  - NLLAT2018 (LAT → NAP). There are no points in Belgian waters, where the nearest value is
    used.
  - M2 and S2 along the boundary, FES2014 vs GTSM 2019. GTSM M2 is up to about 1.5 times
    FES2014 on the north edge.
  - GTSM surge at the boundary points for each storm;
  - ERA5 pressure and wind at each storm peak, plus area-mean wind and pressure;
  - Scheldt discharge 2018–2023 with the storm windows marked.
- **Map** (`zeeland.analysis.webmap`, `reports/dashboard/map.html`). Leaflet 1.9.4,
  vendored.
  - Layers: bed level and its source, model domain and open boundary, boundary forcing
    points, and gauges coloured by the skill of a chosen run.
  - Water level animation on the full grid: one day, 13 July 2021 (spring tide), every 10
    minutes.
  - Basemap: PDOK BRT-Achtergrondkaart. OpenStreetMap needs the folder served over http.
- **Dashboard** (`zeeland.analysis.dashboard`, `reports/dashboard/index.html`). Jinja2
  template with plotly.js basic 2.35.2 vendored. All numbers are precomputed into
  `dashboard_data.js`, and the page opens from disk. Pages:
  - Overview: runs table with headline skill; sort and filter.
  - Model setup: setup figure, grid statistics, boundary points.
  - Stations: gauge map; time series with up to 4 runs overlaid, one panel per period.
  - Tidal constituents: M2, S2 or M4, per run.
  - Skill: sortable table, skill map, run comparison against the target bands, and a Storms
    section (event and gauge: storm skill table and figure).
  - Fields: four snapshots, plus the map with the animation.
  - Provenance: per run, with "Copy as JSON", plus the decision log.

  `--single-file` writes a copy with everything inlined except the map. The whole folder
  is 61 MB (2026-12-23, D-Flow FM animations 20 MB of it), against the spec limit of about
  100 MB.
- **Field runs** (run locally with `--no-write`, not stored in the master; map output every
  10 minutes with velocity, `storevel = 1`; eWaterCycle check passed for all):
  - `campaigns/field_2021.yaml`: 12–14 July 2021, tide only, Manning 0.030
    (`run_20261203_001`, 3.5 min).
  - `campaigns/field_storms_2020_2023.yaml`: the storm forcing of the Phase 5 storm runs, 2
    days of spin-up + 2 days around each peak (`run_20261203_011`–`013`, 9–11 min each,
    about 2.6 GB of map output each).
- **Automatic rebuild:** `scripts/run_campaign.py` rebuilds the dashboard after storing runs,
  both at the end of a campaign and after `--store` (decision log).

## Spec figure set (section 9)

| Figure | Status |
| --- | --- |
| Gauge time series | Done: spring-neap window and a 3-day window around the highest observed level for every run; storm window per event and gauge (`figures --storm <event>`: water level of observed, storm run and tide-only twin, plus observed vs model surge) for Ciara, Corrie and Pia. |
| Constituent comparison | Done (hatyan, nodal factors on, same times for model and observations). |
| Skill table | Done (CSV and Markdown, plus a sortable table in the dashboard). |
| Skill map | Done, on the model domain (matplotlib). No cartopy/contextily basemap: the domain outline is clearer and needs no tiles. |
| Field maps | Done: water level and depth-averaged velocity at the four moments, for the tidal day and each storm (high water = the storm peak); the Fields page selects the field run. |
| Animation | Frame animations on the map (no MP4: decision log), chosen in the map sidebar: one tidal day (13 Jul 2021) and two days around each storm peak (Ciara 9-10 Feb 2020, Corrie 31 Jan-1 Feb 2022, Pia 21-22 Dec 2023), every 10 min. Each has its own colour scale (storms up to +4 m NAP). For sharing: `figures --gif runs/<run_id>` writes a light GIF per storm (96 frames every 30 min, 704 × 558 px, about 1 MB each: Ciara 1.09 MB, Corrie 1.00 MB, Pia 0.87 MB). |
| Model setup figure | Done. SFINCS runs: the 200 m domain (the Oosterscheldekering is not represented). D-Flow FM runs: the D-Flow FM grid coloured by cell bed level, the open boundary and the Oosterscheldekering (thin dams and the three gate openings). |

## Acceptance checks

| Check | Result |
| --- | --- |
| All figures regenerate from scratch for the calibration and validation runs with one command | **Pass**: `dashboard --regenerate` remakes all 26 runs, the comparison, the field maps, the storm table, the storm figures and the map animations (13 min on 2026-12-23, most of it resampling the four D-Flow FM field runs for the animations; 4 min with SFINCS only). |
| Every figure folder has `captions.md` with run id, period and data sources | **Pass**: 48 files on 2026-12-23 (34 stored runs, 9 field runs, 2 comparisons, 3 storm events). |
| Dashboard opens from disk in Chrome and Firefox with the network off, without console errors | **Pass in Chrome**: `scripts/check_dashboard_offline.py` opens all 8 pages and the map from `file://` in Google Chrome for Testing 156 (headless) with all network traffic blocked, and reads the console: 0 messages, 0 errors (`reports/figures/dashboard_check/`, with screenshots; repeated after the D-Flow FM storms and validation were added, again 0 errors). Only the map's basemap stays grey offline; all data layers are local. **Firefox**: rendered from `file://` in headless Firefox on 2026-12-03, console not read (no Firefox automation on the PC). |
| Every run in `/runs/` on the Overview page; every figure within two clicks | **Pass** for all 34 runs (2026-12-23). Charts and images are one click away. Per-run PNG and SVG files are reached through the run's "folder" link, or from the gauge popups on the map. |
| Storing a new run updates the dashboard without manual steps | **Pass**: exercised on 2026-12-21 (D-Flow FM calibration) and 2026-12-23 (FES2022 trial; D-Flow FM storms and validation): `--store` rebuilt the dashboard, which then listed all 34 master runs. |

## Findings

- **Tide too small at the boundary.** SFINCS validation (Jul–Aug 2021) meets the M2 targets at
  0 of 9 gauges, calibration at 1 of 9; the tide is 24–40 cm too small at most gauges, RMSE
  Vlissingen 0.34 m and Hansweert 0.36 m (target 0.15 m). D-Flow FM with FES2022 (the dashboard
  default, `compare_run_20261221_003_vs_run_20261223_009`) is about the same: 0 of 9, M2 14–34
  cm short, RMSE 0.31 / 0.32 m. This is visible on the Stations, Constituents and Skill pages.
- **Storms with the barrier closing.** The D-Flow FM storm figures show the Oosterscheldekering
  closure at Roompot and Stavenisse. The surge panel at Stavenisse is not valid while only one of
  the storm run and its twin is closed (Phase 5 report): Ciara shows a 3.9 m spike there.
- **Wet cells at low tide near Saeftinghe.** A few cells hold high water while the rest of the
  estuary is at low tide. This is probably water trapped in low ground behind higher land in
  the 200 m grid. Not investigated.
- **Wrong boundary in provenance.** `provenance()` recorded "GTSM total water level" as the
  boundary for every run. The text was hard-coded in Phase 4. All campaign runs since then
  were tide-only (FES2014 plus GTSM mean level). Fixed for new runs: `write_case` writes
  `boundary.txt` into the case and provenance reads it. The 11 campaign runs already stored in
  the master (`run_20261201_004/005/015–018`, `run_20261202_001–005`) were corrected on the
  owner's request with `scripts/fix_run_boundary.py`: attributes only, a dated note per run,
  a line in the master history, and the /stations checksum unchanged.

## D-Flow FM update (2026-12-23)

- **Setup figure** (`figures.setup`): model-aware. For a D-Flow FM run it draws the D-Flow FM
  grid (53,814 cells, about 70-800 m as √area) coloured by cell bed level, the open boundary,
  the master boundary points, the gauges and the Oosterscheldekering. The dashboard's Model
  setup page lists the grid of the default run's model.
- **Field runs with D-Flow FM** (PC, `--no-write --start-number 101` so their ids cannot clash
  with runs made on the VM the same day): `campaigns/field_dflowfm_2021.yaml` (tidal day,
  run_20261223_101, 6 min) and `campaigns/field_dflowfm_storms_2020_2023.yaml` (Ciara, Corrie,
  Pia with tide_surge FES2022, ERA5 meteo and the barrier closing through BMI,
  run_20261223_102-104), FES2022, Manning 0.030, map output every 10 min. D-Flow FM cells are
  sampled onto the 200 m grid for the field maps and the map animations
  (`zeeland.analysis.fields`).
- **Dashboard fields**: the latest field run per event (tidal day, each storm) is shown, so the
  D-Flow FM field runs replace the SFINCS ones; the SFINCS field maps stay in their run
  folders under `reports/figures/`.
- **Offline check**: `scripts/check_dashboard_offline.py` (see Acceptance checks).

## Open items

- Firefox: read the console with the network off (manual; only Chrome is automated).
- Done 2026-12-23: the D-Flow FM calibration vs validation comparison
  (`compare_run_20261221_003_vs_run_20261223_009`) is the dashboard default, so the setup page
  shows D-Flow FM; the storm figures (`figures --storm <event>`) and the storm table show the
  D-Flow FM storm pairs. `dashboard` without `--regenerate` only makes missing figures:
  after storing new storm pairs, rerun `figures --storm <event>` (or `--regenerate`).
- Saeftinghe wet cells at low tide: not investigated.
