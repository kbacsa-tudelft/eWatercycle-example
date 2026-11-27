# Zeeland Tidal Model with eWaterCycle: Implementation Spec

Nov 27, 2026 · @Kiran

## 1. Purpose and operating rules

The agent's goal is a calibrated tidal model of the Zeeland delta in D-Flow FM, run through eWaterCycle, with all forcing and validation data in one master dataset that each run reads from and writes back to. The work runs in six phases (sections 4 to 9); each ends with acceptance checks the agent must pass before moving on.

**Scope.** In scope: astronomical tide and, as a second step, storm surge in the Western Scheldt, Eastern Scheldt and adjacent North Sea coast. Out of scope unless the owner adds it: salinity, sediment and morphology, waves, 3D runs, and operational forecasting.

**How to execute this spec.**

1. Work through the phases in order. Phase 4 Stage B (the BMI boundary test) may be run early as a spike, because its result changes the run design in Phase 5.
2. Treat every task as done only when its acceptance check passes and the result is committed with a log entry.
3. Prefer the tools named here. If a named tool, dataset or API has changed or does not exist, find the closest maintained equivalent, record the substitution in the decision log (section 10) and continue.
4. Never invent data. A missing value stays missing (NaN with a QC flag), and a missing dataset is an escalation, not a placeholder.
5. Keep every step reproducible: scripts, not manual edits; pinned versions; inputs regenerated from raw data by one command.

**Stop and ask the owner when:**

- a dataset needs a paid licence, a personal account the agent does not hold, or terms that forbid redistribution;
- a design decision in section 10 is marked "owner decides";
- an acceptance check fails twice after documented fixes;
- compute needs exceed both the personal computer and the high-performance VM, or the VM is not available when Phase 5 starts;
- anything would modify or delete observation data in the master dataset.

**Status reporting.** After each phase, write a short report in `reports/phase-N.md`: what was done, checks passed, deviations from this spec, open questions.

## 2. Background and target architecture

The system has four parts: open data sources, one master dataset, the D-Flow FM model run through eWaterCycle, and an analysis layer. Data moves only through the master dataset, so every run is traceable to one versioned input and every result lands next to the observations it is judged against.

&#91;embedded content: system architecture · data moves only through the master dataset\]

The dashed line is live boundary forcing through BMI; it exists only if the Phase 4 Stage B test passes, otherwise forcing travels through exported input files per run window.

**Why these components**

- **D-Flow FM (Delft3D Flexible Mesh)** is Deltares' standard model for Dutch coastal and estuarine hydrodynamics. Its BMI exposes boundary water levels, cell water levels and structures, which the run cycle needs.
- **Not SFINCS.** An eWaterCycle SFINCS plugin exists, but SFINCS's BMI cannot set boundary water levels during a run and the plugin does not generate forcing. SFINCS remains an option later for fast inundation scenarios.
- **eWaterCycle** supplies the containerized BMI run environment, a reproducible notebook workflow, and the option to couple a catchment model (e.g. wflow for the Scheldt basin) later.
- **CF conventions** in the master dataset give every variable a standard name and units, so tools and later ontology links can find variables by meaning rather than by name.

## 3. Conventions, version control and compute

These conventions apply to every file, script and dataset; deviations go in the decision log.

| Topic | Rule |
| --- | --- |
| Time | UTC everywhere, stored as CF time (`seconds since 1970-01-01 00:00:00`). Convert Rijkswaterstaat data (often MET/CET) on ingest. |
| Vertical datum | NAP for all water levels and bed levels. Record the source datum and the conversion used per dataset (e.g. LAT or MSL offshore). |
| Horizontal CRS | Model grid in RD New (EPSG:28992). Master dataset stores station positions in WGS84 (EPSG:4326) plus RD x/y. |
| Units | SI: m, m s-1, m3 s-1, Pa. Every variable carries `units` and a CF `standard_name` where one exists. |
| Naming | snake\_case for variables and files; station ids as given by the source (e.g. Rijkswaterstaat location codes), never renamed. |
| Run ids | `run_YYYYMMDD_NNN`, one per simulation, never reused. |
| Versions | Pin every package in a lock file; record container image digests, not just tags. |
| Code | Python 3.11+, type hints, `ruff` formatting, tests with `pytest`. |

**Repository layout.**

```
zeeland-tides/
  README.md
  environment/        requirements.lock, Dockerfiles
  data/raw/           downloaded sources, one folder per source + SOURCE.md
  data/master/        master dataset (DVC-tracked, not in Git)
  src/zeeland/        Python package: ingest, master, model, bmi, plugin, analysis
  model/dflowfm/      generated model files (.mdu, grid, .ext, .bc, .xyn)
  notebooks/          exploration and figures only, no logic
  runs/               run working directories (git-ignored)
  reports/            phase reports, figures, decision log
  tests/
```

**Data versioning.** Raw data and the master dataset are tracked with DVC (or dated, checksummed snapshots if DVC is unavailable). Code and small text files are in Git. Nothing under `data/` is edited by hand.

### Version control and code transfer

All code lives in one Git repository so the project moves between the personal computer and the high-performance VM with `git clone` plus one bootstrap script; data moves with DVC, containers through a registry.

| What | Where it lives | How it moves |
| --- | --- | --- |
| Code, tests, notebooks, configs, run scripts, docs | Git repository (GitHub or GitLab, private by default; owner picks the host) | `git push` / `git pull` |
| Raw data, master dataset, generated model inputs | DVC, with a remote both machines can reach (simplest: an SSH remote on the VM's data disk; or an S3-compatible store or SURF Research Drive) | `dvc push` / `dvc pull` |
| Container images | Registry (e.g. GitHub Container Registry), referenced by digest | `docker pull <image>@sha256:<digest>` |
| Run outputs (`runs/`) | Machine where they ran; results go into the master dataset | Master dataset via DVC; raw output files archived per campaign |

**Repository rules**

- `main` is protected and always runnable. Work on branches named `phase-N/<topic>`, merged by pull request after checks pass.
- Tag milestones: `v0.1-phase1` … `v0.6-phase6`, plus a tag for each accepted calibration (e.g. `calib-2019-v1`).
- `.gitignore` covers `data/`, `runs/`, `*.nc`, `*.zarr`, `.venv/`, `.env` and container images.
- Pre-commit hooks: `ruff`, `nbstripout` (no notebook outputs in Git), a block on files over 5 MB, and a secret scanner (e.g. `detect-secrets`).
- CI on every push: lint and unit tests only (no model runs), on the same pinned `requirements.lock`.
- Keep generator scripts in Git, not generated model files; generated inputs go to DVC with their checksums.
- Every run's provenance records the Git commit and a dirty-tree flag; calibration and validation runs are refused from a dirty tree.

**Bootstrap on any machine**

```shell
git clone <repo-url> zeeland-tides && cd zeeland-tides
./scripts/bootstrap.sh   # venv, pip install -r environment/requirements.lock, pip install -e ., dvc pull, pull container by digest
```

`bootstrap.sh` checks that Docker runs without root and writes the eWaterCycle configuration; both machines use the same script and the same Docker setup. Acceptance: a fresh clone on the VM reproduces the 7-day Phase 4 test run within 1e-6 m of the personal-computer run, using the same container digest.

### Compute: personal computer plus high-performance VM

The personal computer is the development machine; a high-performance virtual machine (VM), used like a normal Linux computer over SSH with no job scheduler, runs anything long or repeated. The figures below are estimates to be replaced with measured timings after the Phase 4 test run.

| Resource | Personal computer (minimum) | Personal computer (recommended) | High-performance VM (typical) |
| --- | --- | --- | --- |
| CPU | 4 cores, x86-64 | 8–16 cores, x86-64 | 32–64 vCPUs, x86-64 |
| RAM | 16 GB | 32 GB | 64–128 GB |
| Storage | 150 GB SSD | 500 GB SSD | 1 TB attached data disk, with snapshots |
| OS and containers | Linux, or Windows with WSL2; Docker | Linux; Docker | Linux (same distribution as the personal computer if possible); Docker |
| GPU | Not needed | Not needed | Not needed |

**What runs where**

| Work | Personal computer | High-performance VM |
| --- | --- | --- |
| Phases 1–3, code development, tests | Yes | No |
| Grid and model building (Phase 4 Stage A) | Yes | Optional, for heavy bathymetry interpolation |
| BMI tests and plugin (Phase 4 Stages B and C) | Yes | Re-run once to verify the container |
| Runs up to 7 days | Yes | Optional |
| Calibration sweeps, runs of a month or longer, storm sets | No | Yes, one container per run, several in parallel |
| Figures and dashboard (Phase 6) | Yes | Optional, after a campaign |

**VM rules**

- Set up the VM exactly like the personal computer: same `bootstrap.sh`, Docker, venv and eWaterCycle configuration. No scheduler is assumed.
- Launch campaigns with a run-queue script in the repository (`scripts/run_campaign.py`) that takes a list of run configurations and runs them as parallel processes, each with its own model container. Cap parallel runs so that runs × threads per run stays at or below the vCPU count (e.g. 4 runs × 8 threads on 32 vCPUs); set `OMP_NUM_THREADS` per run. One BMI container cannot run MPI-parallel, so one run never spans more than its own threads.
- Start campaigns inside `tmux` (or as a `systemd` user service) so they survive SSH disconnects; each run writes a log to `runs/<run_id>/run.log` and a status file the queue script reads.
- Each run writes only its own `/runs/<run_id>` group; Zarr stores groups as separate directories, so parallel runs do not collide. Consolidate metadata after a campaign.
- From Phase 5 on, the master dataset on the VM's data disk is authoritative; the personal computer pulls it with `dvc pull` for analysis.
- View the dashboard either by copying `reports/dashboard/` to the personal computer, or through an SSH tunnel to a local web server on the VM (`ssh -L 8000:localhost:8000`, then `python -m http.server` on the VM). Never expose it on a public port.
- Snapshot the data disk before each campaign. If the VM is billed by the hour, stop it when idle; data on the attached disk must survive a restart.

**Runtime and storage rules**

- Rough runtimes for a 150,000–200,000-cell 2D model with a 2–5 s time step: several hours for a 2-month run and about a day for a year on 8 cores. Measure in Phase 4 and update this table.
- Exchange data with the model through BMI every 10 minutes of model time, not every time step: let the model advance its own steps in between (see the Phase 5 loop). This matches the 10-minute gauge data.
- Write full-field output (`_map.nc`) only for short windows (storms, one spring–neap cycle): at about 6 MB per snapshot, 30-minute output for a year exceeds 100 GB. Long runs keep gauge output (`_his.nc`) only.
- Download AHN at 5 m resolution and subset global tide-model files to the North Sea to keep raw data around 20–60 GB.

## 4. Phase 1: Acquire open datasets

Phase 1 delivers every raw input under `data/raw/`, each with a `SOURCE.md` giving origin, retrieval date, licence, citation, units, datum and time zone. Default period: 2018-01-01 to 2023-12-31, chosen to cover calibration, validation and several storm seasons; the owner may change it.

| Dataset | Role | Source and access | Notes |
| --- | --- | --- | --- |
| Tide gauge water levels | Validation (and nesting checks) | Rijkswaterstaat Waterinfo / DDL API via `ddlpy` | Stations at minimum: Vlissingen, Terneuzen, Hansweert, Bath, Roompot Buiten, Stavenisse, plus 2 to 3 North Sea coastal stations. 10-min data, NAP. |
| Nearshore bathymetry | Grid bed level | Rijkswaterstaat vaklodingen | Use the most recent survey per area; record survey years. |
| Offshore bathymetry | Grid bed level | EMODnet Bathymetry DTM | GEBCO as fallback beyond EMODnet coverage. Convert from LAT/MSL to NAP. |
| Land and flats elevation | Wetting/drying | AHN (latest release) | Resample to grid scale; keep dike crests. |
| Tidal constituents | Sea boundary | FES2014 or FES2022 (AVISO, free registration) or TPXO | Registration needed: escalate if no account. |
| Water level time series | Sea boundary (alternative), surge | GTSM output on the Copernicus Climate Data Store | Needs a free CDS account and API key. |
| Wind and air pressure | Surge forcing | ERA5 single levels, Copernicus Climate Data Store | Hourly u10, v10, mean sea-level pressure over the model domain + 1 degree margin. |
| River discharge | Upstream boundary | Scheldt discharge, Flemish waterinfo.be | Daily or hourly; station nearest the tidal limit. |
| Structures | Model geometry | Rijkswaterstaat and Deltares public documentation for the Oosterscheldekering and sluices | Openings, sill levels, widths. Escalate if no public source. |

**Tasks**

- [ ] Write one ingest module per source in `src/zeeland/ingest/`, each downloading to `data/raw/<source>/` and writing `SOURCE.md`.
- [ ] Make downloads idempotent: skip files with matching checksums.
- [ ] Store credentials only in environment variables, never in the repository.
- [ ] Produce `reports/data_inventory.md`: per dataset, spatial and temporal coverage, gaps, datum and licence.

**Acceptance checks**

- [ ] Every dataset above is present or has an escalation entry in the decision log.
- [ ] Gauge records cover at least 90% of the default period, or gaps are listed.
- [ ] A plot of each gauge's raw series shows a tidal signal with a plausible range (roughly 3 to 5 m tidal range in the Western Scheldt).

## 5. Phase 2: Build the master dataset

The master dataset is the single source of truth: the model only reads inputs exported from it, and every run writes its results back into it, never over observations. Use Zarr as the working format (it supports appending along time and parallel writes) and export NetCDF4 snapshots for sharing; if the owner requires NetCDF only, use NetCDF4 groups and add new runs as new groups.

**Schema**

```
/stations                         CF featureType = "timeSeries"
  dims:    station, time
  coords:  station_id, station_name, lon, lat, x_rd, y_rd, time (UTC)
  vars:    water_level(station, time)       standard_name: water_surface_height_above_reference_datum
                                            units: m, datum attribute: NAP
           water_level_qc(station, time)    flag_values / flag_meanings (good, suspect, bad, missing, interpolated)
           role(station)                    "forcing" | "validation"
           source(station)                  "rws_gauge" | "gtsm" | "fes" | ...
/boundary                          virtual stations at the model's open boundary
  dims:    bnd_point, time
  vars:    water_level(bnd_point, time), constituent amplitudes and phases (optional)
/meteo
  dims:    time, lat, lon
  vars:    eastward_wind, northward_wind (m s-1), air_pressure_at_mean_sea_level (Pa)
/discharge
  dims:    station, time
  vars:    water_volume_transport_in_river_channel (m3 s-1)
/runs/<run_id>                     written by Phase 5, one group per run
```

Global attributes: `title`, `version` (semantic), `created`, `history`, `Conventions = "CF-1.10"`, `references`, and a `sources` attribute listing each `SOURCE.md`.

**Tasks**

- [ ] Implement `src/zeeland/master/build.py`: raw data in, master dataset out, one command (`python -m zeeland.master.build --version X.Y.Z`).
- [ ] Harmonize time (UTC), datum (NAP) and units on ingest; log each conversion in `history`.
- [ ] Apply QC: flag spikes, flat lines and gaps; never delete values, only flag them.
- [ ] Assign `role`. A station is either forcing or validation, never both; the build fails if any station has both.
- [ ] Generate `/boundary` virtual stations by extracting tide-model or GTSM water levels at the planned open boundary points (points come from Phase 4; use a provisional boundary line until then).
- [ ] Write a reader API `src/zeeland/master/io.py` with `open_master()`, `forcing_window(start, end)`, `validation_stations()`, and `write_run(run_id, ds, provenance)`.
- [ ] Make `write_run` refuse to write outside `/runs/` and refuse an existing `run_id`.
- [ ] Version every build with DVC and a semantic version; record the version in each run's provenance.

**Acceptance checks**

- [ ] The dataset opens with `xarray` (and `xarray.open_datatree` for groups) without warnings.
- [ ] The IOOS compliance checker reports no CF errors on the NetCDF snapshot.
- [ ] Unit tests cover role exclusivity, the `write_run` guards, and a round trip of a dummy run.
- [ ] A diagnostic notebook plots one week of each station and the boundary series without manual fixes.

## 6. Phase 3: Set up eWaterCycle

Phase 3 ends when an existing model runs end to end through eWaterCycle on the target machine, which proves the container engine, configuration and BMI plumbing before any custom work. Follow the project's README and the "System setup" chapter of the documentation (ewatercycle.readthedocs.io); the steps below are the minimum.

**Tasks**

- [ ] Create a Python virtual environment (venv) and install the packages with pip; conda is not needed for this project:

```shell
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install ewatercycle ewatercycle-leakybucket
pip install hydrolib-core dfm_tools meshkernel xugrid hatyan ddlpy
pip freeze > environment/requirements.lock
```

Why venv is enough: eWaterCycle's README asks for conda only to install ESMValCore, whose dependency `esmpy` cannot be installed with pip. ESMValCore is used solely by eWaterCycle's forcing generators (the `ewatercycle.esmvaltool` module); the core package, plugins and BMI containers install from PyPI. This project builds its forcing from the master dataset with dfm\_tools, so it never calls ESMValTool. The models themselves run in containers and need nothing from the host environment. If the owner later wants eWaterCycle's ESMValTool forcing (e.g. to couple a wflow catchment model), add a separate conda environment for that step only.

- [ ] Install a container engine: Docker on both the personal computer and the VM. Confirm the user can run containers without root.
- [ ] Write the eWaterCycle configuration file (container engine, data and parameter-set directories) as described in the system setup chapter.
- [ ] Confirm `import ewatercycle` and `import ewatercycle.models` succeed in the venv without ESMValCore installed, then run the leaky bucket model through a full cycle: `setup`, `initialize`, `update` loop, `get_value`, `finalize`.
- [ ] Optional warm-up: install the SFINCS plugin (`pip install git+https://github.com/eWaterCycle/ewatercycle-sfincs`) and run its example notebook, to see a hydrodynamic model wrapped as a plugin. Its source (`src/ewatercycle_sfincs/model.py`) is the template for the D-Flow FM plugin in Phase 4.
- [ ] Record all versions (Python, `ewatercycle`, plugins, container engine, image digests) in `reports/phase-3.md`.

**Acceptance checks**

- [ ] The leaky bucket run completes and `finalize()` stops its container cleanly.
- [ ] Re-running the same notebook in a fresh shell gives identical output.

## 7. Phase 4: Build and integrate the tidal model (D-Flow FM)

Phase 4 produces a working D-Flow FM model of Zeeland, proves that its boundary water levels can be driven through BMI, and packages it as an eWaterCycle plugin. No D-Flow FM plugin for eWaterCycle exists as of this spec, so Stage C is new development.

### Stage A: Standalone model

Defaults (owner may change): 2D depth-averaged; domain from the Dutch–Belgian border to the Grevelingen mouth, extending 30 to 50 km offshore; tidal limit of the Scheldt as upstream boundary.

- [ ] Generate an unstructured grid with MeshKernel: about 1 to 2 km cells offshore, refined to about 50 to 100 m in channels and over tidal flats. Target under 200,000 cells.
- [ ] Interpolate bed levels onto the grid in priority order: vaklodingen, then EMODnet, then GEBCO; AHN for flats above the survey coverage. Log which source each area uses.
- [ ] Write the `.mdu` with HYDROLIB-core: wetting and drying on, uniform Manning roughness 0.024 s m-1/3 as a starting value, time step limited by CFL, map output every 30 min, history output every 10 min.
- [ ] Define the sea boundary as water level boundary points; export boundary series for the run window from the master `/boundary` group to `.bc` files with dfm\_tools.
- [ ] Add the Scheldt discharge boundary from the master `/discharge` group.
- [ ] Add ERA5 wind and pressure from `/meteo` (surge runs only; tide-only runs leave meteo off).
- [ ] Write observation points (`.xyn`) for every validation station, positioned on the nearest wet cell.
- [ ] Represent the Oosterscheldekering as gates (or a general structure) at its openings, open by default.
- [ ] Run 7 days with the standalone `dflowfm` executable or a Deltares container.

Acceptance: the run completes without instability; water levels at Vlissingen show a semidiurnal tide within about 30% of observed amplitude before calibration.

### Stage B: BMI tests (run early as a spike)

Verified in the Delft3D source (`unstruc_bmi.F90` and its generated include files, main branch, November 2026): `zbndz` (water level at boundary points) is settable through `set_var_slice`; `s1` (water level per cell) is readable; structures are settable by name, e.g. `gates/<id>/door_height`; lateral and source discharges are settable via `laterals/<id>/water_discharge` and `sourcesinks/<id>/discharge`. Whether a set `zbndz` survives the model's own boundary update is NOT yet verified.

- [ ] Build or obtain the D-Flow FM shared library (`libdflowfm.so`) matching the executable used in Stage A.
- [ ] Load it from Python with Deltares' `xmipy` (or `ctypes` directly) and run the Stage A model step by step.
- [ ] Read `s1` at the observation cells and compare with the standalone `_his.nc`: values must match to 1e-6 m.
- [ ] Test boundary override: set `zbndz` to a constant 1.0 m for 6 hours. Pass if water levels near the boundary converge to about 1.0 m. Test twice: with the `.bc` series present, and with a placeholder constant series.
- [ ] Build the mapping from master `/boundary` points to the index order of `zbndz`, and store it in `model/dflowfm/boundary_map.json`.
- [ ] Test a gate: change `door_height` on one Oosterscheldekering gate and confirm a change in flow through that opening.

Decision gate: if the override works, Phase 5 uses live forcing. If not, Phase 5 uses windowed runs with restart files, and the agent records this in the decision log and continues.

### Stage C: eWaterCycle plugin

- [ ] Write `src/zeeland/bmi/dflowfm_bmi.py`: a `bmipy.Bmi` class wrapping the library. Map `get_value`, `set_value`, `get_value_at_indices`, `set_value_at_indices` (via `set_var_slice`), grid and time methods. Convert model time (seconds since `RefDate`) consistently.
- [ ] Build a container image (`environment/Dockerfile.dflowfm`) with D-Flow FM, the adapter and a `grpc4bmi` server; publish it to a registry and record the digest.
- [ ] Write the plugin package `ewatercycle-dflowfm` modelled on `ewatercycle-sfincs`: a `ContainerizedModel` subclass whose parameter set is `model/dflowfm/` and whose config file is the `.mdu`; `setup()` patches `TStart`, `TStop` and `RefDate` from ISO 8601 arguments.
- [ ] Register it through the `ewatercycle.models` entry point and add a usage notebook.
- [ ] Optional: a custom forcing class reading the master dataset.

```python
class DFlowFM(ContainerizedModel):
    bmi_image: ContainerImage = ContainerImage("<registry>/dflowfm-grpc4bmi@sha256:<digest>")

    def _make_cfg_file(self, **kwargs) -> Path:
        # copy the .mdu from the parameter set; patch TStart/TStop/RefDate from kwargs
        ...
```

Acceptance: a 7-day run through eWaterCycle gives the same `s1` at all observation points as the standalone run (tolerance 1e-6 m), and `finalize()` stops the container.

## 8. Phase 5: Simulations

Phase 5 delivers a calibrated tide-only baseline, an independent validation, and surge runs for selected storms, each stored in the master dataset as a `/runs/<run_id>` group with full provenance.

**Run cycle (pull, run, push)**

1. Pull: `forcing_window(start, end)` from the master; export to model inputs.
2. Run through eWaterCycle. With live forcing (Stage B passed), set `zbndz` each step from the master boundary series via `boundary_map.json`. With windowed runs, run chunks of 1 to 7 days chained with restart files.
3. Read `s1` at the validation cells with `get_value_at_indices` each output step (10 min). Do not pull full fields through gRPC every step; full fields come from `_map.nc`.
4. Push: `write_run(run_id, ds, provenance)` with this provenance at minimum: D-Flow FM version and image digest, plugin version, hash of the `.mdu` and every input file, master dataset version, forcing window, roughness setting, and git commit.

Live-forcing loop, for reference:

```python
dt_exchange = 600  # s; exchange every 10 min of model time, matching gauge data
while model.time < model.end_time:
    t = model.time_as_datetime
    wl = bnd.water_level.sel(time=t, method="nearest").values[order]  # order from boundary_map.json
    model.set_value("zbndz", wl)
    model.bmi.update_until(model.time + dt_exchange)  # model runs its own steps in between
    s1 = model.get_value_at_indices("s1", gauge_cells)
```

Stage B must confirm that a boundary value set once per exchange holds across the model's internal steps; if it does not, set it every step or fall back to windowed runs.

**Run plan**

| Run | Period (default) | Forcing | Purpose |
| --- | --- | --- | --- |
| Spin-up test | 7 days | Tide only | Confirm the model stabilizes within 2 to 3 days |
| Calibration | 2019 (one year), or at least 2 months | Tide only | Tune roughness |
| Validation | 2021 (one year), or at least 2 months | Tide only | Independent skill check, no tuning |
| Surge events | 2 to 3 storms, each about 10 days | Tide, ERA5 wind and pressure, discharge | Storm response; owner confirms event dates |

**Calibration**

- [ ] Compute tidal constituents at each validation gauge from observations and model with `hatyan` (or UTide); use the same analysis settings for both.
- [ ] Objective: minimize the M2 amplitude error and phase error, with S2 and M4 as secondary targets.
- [ ] Tune Manning roughness, first uniform, then by zone (offshore, channels, flats) if needed. Limit to 3 zones to avoid overfitting.
- [ ] Record every calibration run as its own `/runs/` group with the roughness values in provenance.

**Acceptance targets (owner may tighten)**

- [ ] M2 amplitude error within 10 cm and phase error within 10 degrees at every validation gauge.
- [ ] Water level RMSE below 15 cm over the validation year at Vlissingen and Hansweert.
- [ ] No run modifies `/stations`; a checksum of `/stations` before and after each run matches.

## 9. Phase 6: Visualization

Phase 6 turns the runs into a standard figure set and one HTML dashboard that gathers them all, both generated by one command from the master dataset and the run outputs, so every figure can be regenerated for any `run_id`.

| Figure | Content | Tooling | Output |
| --- | --- | --- | --- |
| Gauge time series | Observed vs modelled water level per validation station, a spring-neap window and a storm window | xarray, matplotlib | PNG + SVG per station |
| Constituent comparison | M2, S2, M4 amplitude and phase, observed vs modelled, per gauge | hatyan or UTide, matplotlib | One summary figure |
| Skill table | RMSE, bias, M2 amplitude and phase error per gauge | pandas | CSV + Markdown table |
| Skill map | Station markers coloured by RMSE or M2 error over the model domain | cartopy or contextily | PNG |
| Field maps | Water level and depth-averaged velocity at high water, low water, peak flood and peak ebb | dfm\_tools / xugrid | PNG |
| Animation | One tidal cycle and one storm event over both estuaries | xugrid, matplotlib animation | MP4 |
| Model setup figure | Grid, bathymetry, boundary points, gauges, Oosterscheldekering | MeshKernel / xugrid | PNG |

**Tasks**

- [ ] Implement `src/zeeland/analysis/figures.py` with one function per figure, taking `run_id` as input; `python -m zeeland.analysis.figures --run <run_id>` writes all figures to `reports/figures/<run_id>/`.
- [ ] Use colour-blind-safe palettes; label units on every axis; state the datum (NAP) and time zone (UTC) on time series plots.
- [ ] Build the HTML dashboard described below after the figures, from the same functions.

### Dashboard

The dashboard is a static, self-contained HTML site that centralizes every Phase 6 output, so the owner can browse all runs and figures in a browser without Python or a server. It is rebuilt by `python -m zeeland.analysis.dashboard` and automatically after each `write_run`, and written to `reports/dashboard/index.html`.

| Page | Content | Interactivity |
| --- | --- | --- |
| Overview | Project summary, master dataset version, table of all runs (run id, type, period, master version, headline skill) | Sort and filter runs; links to each run |
| Model setup | Setup figure, grid statistics (cells, resolution range), boundary points, structures | Zoom on the setup figure |
| Stations | Map of validation gauges coloured by skill; observed vs modelled water level per gauge | Click a gauge to open its time series; overlay up to 4 runs; zoom and pan |
| Tidal constituents | M2, S2, M4 amplitude and phase, observed vs modelled, per gauge | Switch constituent and run |
| Skill | Skill table and skill map; calibration runs side by side | Sort by metric; compare two runs |
| Fields | Water level and velocity snapshots (high water, low water, peak flood, peak ebb); tidal-cycle and storm animations | Step through snapshots; play MP4 in place |
| Provenance | Full provenance of the selected run; the decision log | Copy provenance as JSON |

**Build rules**

- Stack: Jinja2 templates for the pages and Plotly for interactive charts. Bundle `plotly.js` locally or inline; no CDN, so the dashboard works offline.
- Data flow: Python precomputes everything (skill, constituents, downsampled series) into JSON next to the HTML; the browser only displays, never recomputes.
- Reuse the Phase 6 figure functions; static figures (maps, setup, animations) are embedded as files, not regenerated in the browser.
- Downsample long series for display (e.g. hourly beyond 30 days); link to the full-resolution data in the master dataset.
- Keep the whole dashboard under about 100 MB; offer a single-file export (`--single-file`, assets inlined) for sharing smaller run sets.
- Label every chart with units, NAP and UTC; use the same colour-blind-safe palette as the figures; keep run colours consistent across pages.
- The dashboard is read-only: it never writes to the master dataset.

**Acceptance checks**

- [ ] All figures regenerate from scratch for the calibration and validation runs with one command.
- [ ] Every figure file has a caption in `reports/figures/<run_id>/captions.md` stating run id, period and data sources.
- [ ] The dashboard opens from disk in current Chrome and Firefox with the network disabled and no console errors.
- [ ] Every run in `/runs/` appears on the Overview page, and every Phase 6 figure is reachable within two clicks.
- [ ] Adding a new run and calling `write_run` updates the dashboard without manual steps.

## 10. Risks, decisions and the decision log

The largest risk is that boundary water levels set through BMI are overwritten by the model; the Stage B spike exists to settle it early, and windowed runs are the fallback.

**Risks**

| Risk | Likelihood | Impact | Mitigation |
| --- | --- | --- | --- |
| `zbndz` overrides are overwritten each step | Medium | Live forcing impossible | Placeholder boundary series; else windowed runs with restarts |
| D-Flow FM library build fails or no Linux container available | Medium | Blocks Stages B and C | Use a Deltares-provided container; escalate if neither works |
| Tide model or CDS account not available | Medium | No sea boundary | Escalate; GTSM and FES are alternatives to each other |
| Datum or time zone mismatch in gauge data | High if unchecked | Wrong calibration | Harmonize on ingest; plot raw vs harmonized series |
| Bathymetry gaps between vaklodingen and EMODnet | Medium | Local errors in channels | Log coverage per area; check depth continuity at seams |
| gRPC transfer too slow for per-step access | Low to medium | Long runs | `get_value_at_indices` only; full fields from `_map.nc` |
| Run writes corrupt the master dataset | Low | Data loss | Zarr with run groups, write guards, DVC snapshots before each campaign |

**Decisions for the owner**

- [ ] Confirm the simulation period (default 2018 to 2023) and the calibration and validation years.
- [ ] Confirm the domain extent and whether Grevelingen and the Haringvliet mouth are included.
- [ ] Choose the sea-boundary source: FES/TPXO constituents or GTSM time series.
- [ ] Name the storm events for surge runs.
- [ ] Confirm Zarr as the working format with NetCDF snapshots, or require NetCDF only.
- [ ] Approve compute resources beyond one workstation, if needed.
- [ ] Decide whether to contribute the D-Flow FM plugin upstream to the eWaterCycle project.

**Decision log.** Keep `reports/decision_log.md` as a table with one row per decision, newest first:

| Date | Decision | Reason | Alternatives considered | Decided by |
| --- | --- | --- | --- | --- |
| YYYY-MM-DD | Example: windowed runs instead of live forcing | `zbndz` override overwritten in Stage B test | Patch D-Flow FM BMI | Agent, owner informed |

## 11. References and verification status

Facts marked "verified" were checked in source code or documentation on GitHub on 27 November 2026; everything else comes from general knowledge as of mid-2026 and the agent must confirm it before relying on it.

| Item | Status | Where |
| --- | --- | --- |
| eWaterCycle install steps (conda-lock, pip, plugins) | Verified | [eWaterCycle/ewatercycle README](https://github.com/eWaterCycle/ewatercycle) |
| System setup steps and hardware guidance (8 GB RAM, 200 GB storage) | Verified | `docs/system_setup.rst` in the same repository |
| eWaterCycle licence: Apache 2.0 | Verified | `LICENSE` and `CITATION.cff` in the same repository |
| SFINCS plugin and its structure | Verified | [eWaterCycle/ewatercycle-sfincs](https://github.com/eWaterCycle/ewatercycle-sfincs) |
| SFINCS BMI cannot set boundary water levels | Verified | `source/src/sfincs_bmi.f90` in [Deltares/SFINCS](https://github.com/Deltares/SFINCS) |
| D-Flow FM BMI: `zbndz` settable, `s1` readable, structures and laterals settable | Verified | `unstruc_bmi.F90`, `bmi_get_var.inc`, `bmi_set_var_slice.inc` in [Deltares/Delft3D](https://github.com/Deltares/Delft3D) |
| No eWaterCycle D-Flow FM plugin exists | Checked likely repository names only | eWaterCycle GitHub organization |
| `zbndz` override survives the model's boundary update | Not verified | Stage B test |
| Tool names and APIs: HYDROLIB-core, dfm\_tools, MeshKernel, xmipy, xugrid, hatyan, ddlpy | From knowledge; confirm current APIs | Deltares and Rijkswaterstaat GitHub organizations |
| Dataset access routes (vaklodingen, EMODnet, AHN, FES, GTSM on CDS, ERA5, waterinfo.be) | From knowledge; confirm endpoints and licences | Provider websites |
| Default calibration targets and roughness value | Engineering judgement | Owner to confirm |

Key publication: Hut et al. (2022), "The eWaterCycle platform for open and FAIR hydrological collaboration", *Geoscientific Model Development*. Confirm the full citation before use.
