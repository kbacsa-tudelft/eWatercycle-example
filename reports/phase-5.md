# Phase 5 report: simulations (calibration, validation, storms)

Date: 2026-12-03, D-Flow FM sections updated 2026-12-23 · Machines: personal computer (Fedora Linux, 8 cores) and the VM (16 cores,
64 GB) · Status: **interim**. The sections up to "Corrections and incidents" describe the first
pass with SFINCS v2.0.2, standing in for D-Flow FM, run through eWaterCycle
(`zeeland.plugin.sfincs.Sfincs`). "D-Flow FM rerun" repeats the whole run plan with D-Flow FM
(`zeeland.plugin.dflowfm.DflowFM`): spin-up, calibration, FES2022 trial, validation and storms
with the Oosterscheldekering closing. All runs are stored in the master
dataset v0.2.0 under `/runs/`, with provenance. The `/stations` checksum is unchanged
(`59856982…`).

## What was done

- **Run cycle** (`scripts/run_campaign.py`). Campaign YAML files run as parallel eWaterCycle
  containers, each pinned to 4 CPUs (`cpuset`). Each run:
  - pulls its forcing from the master and writes the SFINCS case;
  - runs, sampling water level at the 9 validation gauges every 10 minutes of model time;
  - checks the samples against SFINCS's own `sfincs_his.nc`: within 1 cm after the spin-up
    (decision log);
  - is stored with `write_run` while `/stations` is guarded by checksum.

  Runs on the VM use `--no-write` and are stored on the PC with `--store`. Run ids:
  `run_YYYYMMDD_NNN`, never reused.
- **Boundaries** (`zeeland.model.sfincs`, `zeeland.model.tide`):
  - `tide`: mean GTSM level 2018–2023 + FES2014 tide (hatyan prediction, nodal factors), for
    calibration and validation.
  - `tide_surge`: the same + GTSM non-tidal residual. The residual is GTSM total minus GTSM's
    own hatyan tide over the year; gaps up to 1 h are filled. Used for storms.
  - Each case records its boundary in `boundary.txt`, which goes into the provenance.
- **Storm forcing** (`zeeland.model.meteo`):
  - ERA5 wind and pressure on a 10 km RD grid (SFINCS NetCDF in the HydroMT-SFINCS layout),
    with wind turned to grid north, `baro = 1` and the default wind drag. The orientation was
    checked with two 1-day test runs (decision log).
  - Scheldt discharge at Schelle as a point source at the eastern end of the Western Scheldt.
- **Analysis**:
  - `zeeland.analysis.harmonics`: hatyan constituents of model and observations, same
    settings; M2 vector-error cost.
  - `zeeland.analysis.storms`: peak, timing, surge and RMSE per event.

| Run (spec run plan) | Runs | Period | Where |
| --- | --- | --- | --- |
| Spin-up test | run_20261201_004, _005 | 26 Feb / 1 Mar – 8 Mar 2019 | PC |
| Calibration, uniform Manning 0.018–0.032 | run_20261201_015–018, run_20261202_001–004 | Mar–Apr 2019 (+3 days spin-up) | VM |
| Validation, Manning 0.030 | run_20261202_005 | Jul–Aug 2021 (+3 days spin-up) | VM |
| Storms: storm run + tide-only twin | Ciara run_20261203_008 / _003, Corrie _009 / _005, Pia _010 / _007 | 10 days per event (+3 days spin-up) | PC |

## Spin-up

Starting 3 days apart, all gauges agree within 1 cm after 0.9 days and within 2–3 mm from day
1.5. Every Phase 5 run uses 3 days of spin-up, which is left out of all analysis.

## Calibration (Mar–Apr 2019, tide only)

Uniform Manning was tuned on the RMS M2 vector error over the 9 gauges
(`reports/figures/phase5/calibration_uniform_manning.png`):

| Manning (s m-1/3) | 0.018 | 0.020 | 0.022 | 0.024 | 0.026 | 0.028 | **0.030** | 0.032 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| M2 cost (m), all gauges | 0.55 | 0.49 | 0.44 | 0.39 | 0.35 | 0.33 | **0.31** | 0.31 |

The chosen value is **0.030**. More roughness fixes the timing in the estuary (Bath phase −30°
→ −10°) but shrinks the tide. Roughness zones (spec step 2) were not tried: the remaining error
is mostly amplitude, and that is set at the boundary (see below).

## Validation (Jul–Aug 2021, Manning 0.030, no tuning)

| Target (spec section 8) | Calibration 2019 | Validation 2021 |
| --- | --- | --- |
| M2 amplitude within 10 cm | 2 of 9 gauges | 1 of 9 |
| M2 phase within 10° | 8 of 9 | 7 of 9 (Bath −13°, Stavenisse −19°) |
| Both, at every gauge | **no** (1 of 9) | **no** (0 of 9) |
| RMSE < 0.15 m, Vlissingen / Hansweert | 0.42 / 0.43 m: **no** | 0.34 / 0.36 m: **no** |
| `/stations` unchanged | yes | yes |

The model tide is 24–40 cm too small at most gauges in validation, against 19–35 cm in
calibration; phase is mostly within 10°. The RMSE compares tide-only runs with observations
that include surge, so it overstates the tidal error. It is still more than twice the target.
Figures: `reports/figures/compare_run_20261202_003_vs_run_20261202_005/` and the dashboard.

**Why the targets are missed.** The FES2014 boundary tide is 2–12% too small, and with the
open boundary close to the coast that error carries straight through to the gauges. Friction
cannot raise the amplitude without spoiling the phase. Per the owner's decision, calibration
tuned roughness only; correcting the boundary was ruled out (decision log). The candidates
are: scale the FES amplitude at the boundary, try FES2022, move the boundary further offshore,
or switch to D-Flow FM. FES2022 and D-Flow FM have been tried since (see "D-Flow FM rerun"):
both help a little, and the amplitude deficit remains.

## Storms (owner's choice: Ciara 2020, Corrie 2022, Pia 2023)

The storm run has the `tide_surge` boundary plus ERA5 wind and pressure plus discharge. Its twin
has the tide-only boundary plus discharge. Model surge = storm run minus twin. Observed surge =
observations minus a hatyan tidal prediction from the observations of that year. Full table:
`reports/figures/phase5/storm_skill.md`.

Open-coast and Western Scheldt gauges (Vlissingen, Terneuzen, Hansweert, Bath, Cadzand,
Westkapelle):

| Event | Peak error (m) | Peak timing (min, + = late) | Surge peak model / observed | Surge RMSE (m) | RMSE storm run / tide twin (m) |
| --- | --- | --- | --- | --- | --- |
| Ciara, Feb 2020 | −0.54 to −0.79 | 0 to +50 | 80–86 % | 0.11–0.17 | 0.26–0.45 / 0.61–0.84 |
| Corrie, Jan 2022 | −0.71 to −0.88 | −10 to +40 | 86–94 % | 0.10–0.15 | 0.31–0.48 / 0.56–0.74 |
| Pia, Dec 2023 | −0.61 to −0.82 | −40 to +40 | 91–95 % | 0.08–0.13 | 0.32–0.53 / 0.54–0.79 |

- **Surge:** reproduced well. The peak is 80–95% of observed and the timing is right. Surge
  RMSE is 0.08–0.17 m.
- **Peak water levels:** 0.5–0.9 m too low. Most of this is the tide deficit from validation
  (spring high water about 0.5 m low at Vlissingen), and the rest is the 0.1–0.4 m surge deficit. The
  surge forcing is not the main problem.
- **RMSE:** the storm forcing halves it, but it stays above the 0.15 m tide target, again
  because of the tide amplitude.
- **Surge definition:** the surge peaks here are the maximum non-tidal residual at any time.
  They are larger than Rijkswaterstaat's "opzet" at high water (0.9–1.9 m in
  `reports/storm_events.md`). Model and observations use the same definition.
- **Not judged (barrier open in SFINCS, closed in reality):** Roompot and Stavenisse.
  - The model lets the surge into the Eastern Scheldt. At Stavenisse in Pia the model surge
    peak is 1.51 m against 1.31 m observed.
  - The 720-minute "timing" at Stavenisse for Pia is the search edge, not a real peak.
  - Brouwershavense Gat (outside, north) is judged and fits best: Ciara peak error −0.06 m.

## Acceptance (spec section 8)

| Check | Result |
| --- | --- |
| Constituents from model and observations with hatyan, same settings | Pass |
| Objective M2 amplitude and phase; S2 and M4 secondary | Pass: M2 vector-error cost; S2 and M4 reported |
| Manning uniform first, then up to 3 zones if needed | Uniform done. Zones not tried: the error is in the boundary amplitude (owner: roughness only) |
| Every calibration run in `/runs/` with roughness in provenance | Pass (8 runs) |
| M2 within 10 cm and 10° at every gauge | **Fail**: 0 of 9 in validation |
| RMSE < 0.15 m at Vlissingen and Hansweert over the validation period | **Fail**: 0.34 / 0.36 m (2 months, not a year; decision log) |
| `/stations` checksum unchanged by every run | Pass |

## Corrections and incidents

- **Boundary provenance.** Until 2026-12-03 every run's provenance named the GTSM total water
  level. The 11 tide-only runs were corrected in place on the owner's request
  (`scripts/fix_run_boundary.py`): attributes only, a dated note per run and a master history
  line. New runs record their boundary from the case.
- **VM campaign launched twice.** Runs 006–012 are incomplete and were not stored. Runs
  013/014/019 failed the his check in the first hours only; the check now applies after the
  spin-up.
- **First storm campaign.** The storm runs 002/004/006 stopped before running: GTSM has
  isolated 10–50 minute gaps. These are now filled in the surge residual, and the runs were
  repeated as 008–010.

## D-Flow FM rerun (2026-12-10, PC)

The Phase 5 runs repeated with D-Flow FM (Phase 4 Stages A-C): sea boundary set live through
BMI (5 substeps per 600 s exchange), Scheldt lateral, Oosterscheldekering as general structures.
Campaigns `campaigns/dflowfm_*.yaml`, image `sha256:0b3af9c1...` (patched adapter).
Every run's eWaterCycle samples equal its own `zeeland_his.nc` (0 m, tolerance 1e-6 m).

**Spin-up** (run_20261210_001 / _002, starts 26 Feb and 1 Mar 2019, tide only, Manning 0.024):
largest difference over the nine gauges 30 cm after 6 h, 1.6 cm after 18 h, 0.8 cm after
1 day and 0.26 cm after 4 days. The 3-day spin-up of the SFINCS runs is kept. Wall clock
42-50 min for 8-11 days, two runs side by side on 4 threads each.

**Calibration** (VM, campaign `dflowfm_calibration_2019`, run_20261221_001–004; Mar–Apr 2019
after 3 days spin-up, tide only, FES2014; about 2.5 h per run, 4 side by side):

| Manning (s m-1/3) | 0.022 | 0.026 | **0.030** | 0.034 |
| --- | --- | --- | --- | --- |
| M2 cost (m), all gauges | 0.357 | 0.298 | **0.289** | 0.328 |
| M2 amplitude error range (m) | −0.26 to −0.07 | −0.29 to −0.11 | −0.31 to −0.14 | −0.38 to −0.14 |
| M2 phase within 10° | 6 of 9 | 7 of 9 | 8 of 9 | 9 of 9 |
| RMSE Vlissingen / Hansweert (m) | 0.39 / 0.48 | 0.39 / 0.42 | 0.41 / 0.42 | 0.44 / 0.47 |

The chosen value is again **0.030** (decision log 2026-12-23); the minimum lies inside the
range, so no follow-up sweep is needed. At 0.030 every phase is within ~3° except Bath (−6.5°)
and Stavenisse (−12.5°), and the M2 amplitude is 14–31 cm too small at every gauge, so no gauge
meets both targets. Bias is within ±0.11 m. With SFINCS (no barrier) Stavenisse had almost no
amplitude error, so the simplified Oosterscheldekering probably damps the Eastern Scheldt tide.

**FES2022 trial** (VM, campaign `dflowfm_fes2022_trial_2019`, run_20261223_001 / _002; compared
on 1–18 Mar 2019 with `scripts/compare_tide_models.py`, tables in
`reports/figures/phase5/dflowfm_fes2022_trial.md`):

| Manning | M2 cost FES2014 → FES2022 (m) | Gauges meeting both M2 targets |
| --- | --- | --- |
| 0.030 | 0.246 → **0.216** | 0 → 1 (Brouwersdam) |
| 0.026 | 0.249 → 0.237 | 0 → 1 (Brouwersdam) |

FES2022 brings the M2 amplitude 2–5 cm closer at every gauge (its M2 at the boundary points is
0.4–6.3% higher than FES2014's). The coastal gauges remain 17–25 cm short at Manning 0.030 and
Stavenisse stays about 11° late. FES2022 is the default boundary tide from 2026-12-23
(decision log); older campaigns pin `tide_model: fes2014` so they reproduce as reported.

**Validation** (VM, campaign `dflowfm_validation_2021`, run_20261223_009 FES2022 /
run_20261223_010 FES2014; Jul–Aug 2021 after 3 days spin-up, tide only, Manning 0.030, no
tuning; about 2 h per run). Figures: `reports/figures/compare_run_20261221_003_vs_run_20261223_009/`
(calibration vs validation, the dashboard default) and
`reports/figures/phase5/dflowfm_fes2022_validation.md` (FES2014 vs FES2022, same window):

| Target (spec section 8) | Calibration 2019 (FES2014) | Validation 2021, FES2014 | Validation 2021, **FES2022** |
| --- | --- | --- | --- |
| M2 amplitude within 10 cm | 0 of 9 | 0 of 9 | 0 of 9 |
| M2 phase within 10° | 8 of 9 | 8 of 9 | 7 of 9 (Bath −10.0°, Stavenisse −13°) |
| RMSE < 0.15 m, Vlissingen / Hansweert | 0.41 / 0.42 m: **no** | 0.33 / 0.34 m: **no** | 0.31 / 0.32 m: **no** |

On the same window FES2022 beats FES2014 at every gauge: M2 amplitude 2–4 cm closer
(Vlissingen −37 → −34 cm) and RMSE 0.01–0.02 m lower. The M2 amplitude is still 14–34 cm short
(coast −32 to −34 cm, Brouwersdam and Stavenisse −14 to −15 cm), slightly more than in the
2019 calibration. The deficit is a property of the boundary, not of the period.

**Storms** (VM, campaign `dflowfm_storms_2020_2023`, run_20261223_003–008; same events and
windows as SFINCS; FES2022, Manning 0.030, ERA5 wind and pressure; barrier closing through BMI in
both runs of a pair; 26–29 min per run). Full table: `reports/figures/phase5/storm_skill.md`.

Open-coast and Western Scheldt gauges (as in the SFINCS table above):

| Event | Peak error (m) | Peak timing (min, + = late) | Surge peak model / observed | Surge RMSE (m) | RMSE storm run / tide twin (m) |
| --- | --- | --- | --- | --- | --- |
| Ciara, Feb 2020 | −0.43 to −0.68 | −30 to +50 | 77–88 % | 0.10–0.17 | 0.23–0.36 / 0.59–0.77 |
| Corrie, Jan 2022 | −0.60 to −0.82 | −10 to +30 | 87–96 % | 0.10–0.15 | 0.28–0.39 / 0.54–0.67 |
| Pia, Dec 2023 | −0.59 to −0.78 | −40 to 0 | 88–96 % | 0.08–0.14 | 0.30–0.46 / 0.52–0.72 |

Mean over the gauges outside the barrier, D-Flow FM vs SFINCS: peak error 0.44 vs 0.59 m (Ciara),
0.64 vs 0.77 m (Corrie), 0.61 vs 0.66 m (Pia); RMSE of the storm run 0.26 vs 0.31, 0.31 vs
0.34, 0.34 vs 0.38 m. Surge RMSE is the same as in SFINCS to within 0.01 m per gauge.

- **Peaks** are 0.1–0.2 m closer than with SFINCS but still 0.4–0.8 m low: about 0.3 m is the
  tide amplitude deficit (validation), the rest is a 0.2–0.5 m shortfall of the surge peak that
  SFINCS shares, so it lies in the forcing (GTSM residual at the boundary or ERA5 wind drag), not in
  the model.
- **Barrier gauges are now judged.** The closure is modelled, and the storm run follows the
  observed level at Stavenisse through the closure. RMSE Stavenisse: 0.26 / 0.40 / 0.32 m
  (SFINCS 0.44 / 0.42 / 0.44 m); Roompot 0.20 / 0.25 / 0.27 m.
- **Closure timing.** The model closes on a perfect forecast of +3.0 m NAP at Roompot Buiten,
  3 h ahead: Ciara 2020-02-10 10:00 (real: shortly after 12:00), Corrie 2022-01-31 08:30 (real:
  10:25), Pia 2023-12-21 16:50 (real: no time published). It closes about 2 h early, which
  keeps the basin about 0.3–0.5 m below the observed level during the closure.
- **Surge at Stavenisse is not valid.** The tide-only twin closes at the same time (the criterion is
  observed) but reopens on its own levels, at a different time from the storm run: Ciara 07:20 the
  next day instead of 18:10, Corrie 17:00 instead of 04:10 the next day, Pia 13:10 instead of
  11:50. While one run is closed and the other open, storm minus twin is not a surge: Ciara shows a
  3.90 m "model surge" at Stavenisse (observed 1.65 m). The surge columns for Stavenisse are not
  used; its water-level peak and RMSE are valid. Making the twin replay the storm run's gate
  times was considered and not done (owner, 2026-12-23; decision log).
- The 720-minute "timing" at Stavenisse for Pia is again the search edge, not a real peak.

## Open items

- Boundary tide amplitude: FES2022 adopted (2026-12-23) but the coast is still 17–25 cm short
  in M2 with D-Flow FM. Owner decision on FES amplitude scaling or nesting in DCSM-FM (or a
  boundary further offshore); without it the M2 and RMSE targets cannot be met.
- Oosterscheldekering: modelled in D-Flow FM (general structures, closure through BMI). The
  closure is about 2 h early against the storm reports; the schematisation is simplified
  (Stavenisse M2 phase −13°). Rijkswaterstaat's Oosterschelde model was requested.
- Validation over a full year (spec default) instead of 2 months: about 30 h on the VM.
- DVC remote: needs the VM SSH host and data-disk path. Until then the PC master is the
  reference.
- D-Flow FM: spin-up, calibration, the FES2022 trial, validation and storms are done and stored.
- Storm surge peaks 0.2–0.5 m short in both models: check the GTSM residual at the boundary and
  the wind drag before a storm-specific calibration.
