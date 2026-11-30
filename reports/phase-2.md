# Phase 2 report: master dataset

Date: 2026-11-30 · Version built: **0.1.0** · Machine: personal computer (Fedora Linux 43)

## What was done

- `python -m zeeland.master.build --version 0.1.0` builds `data/master/zeeland_master.zarr`
  (129 MB, Zarr format 2, consolidated) from `data/raw/` in about 3 minutes. Settings live in
  `src/zeeland/master/config.yaml` (period, station roles, provisional boundary, datum reference
  gauges, QC thresholds).
- Groups as in spec section 5: `/stations` (9 RWS gauges, 10-min, 2018–2023), `/boundary`
  (23 points, GTSM water level + 34 FES2014 constituents), `/meteo` (ERA5 hourly), `/discharge`
  (Melle, Schelle daily), `/runs` (empty).
- Every conversion is in the root `history` attribute (UTC, NAP, units, QC rules, GTSM offset).
  `sources` lists every `SOURCE.md`.
- QC (`master/qc.py`) only flags values (good, suspect, bad, missing, interpolated) and never
  changes them. RWS validation status is kept as `rws_status`.
- Reader API (`master/io.py`): `open_master()`, `forcing_window(start, end)`,
  `validation_stations()` and `write_run(run_id, ds, provenance)`. `write_run` accepts only
  `run_YYYYMMDD_NNN`, refuses an existing run, writes only to `/runs/<run_id>`, and stamps the
  master version into the run's attributes.
- `python -m zeeland.master.export` writes a NetCDF4 snapshot (one flat file per group,
  `data/master/snapshot/`) and checks it with the IOOS compliance checker (`reports/cf_check.md`).
- `notebooks/02_master_diagnostics.ipynb` (display only; logic in `master/diagnostics.py`) shows
  one week of every station and boundary series: `reports/figures/phase2/`.
- `data/master/` is tracked by DVC (`data/master.dvc`).

## Key numbers

| Item | Value |
| --- | --- |
| GTSM MSL → NAP offset | −0.0961 m (Vlissingen −0.090, Westkapelle −0.090, Cadzand 2 −0.108) |
| Boundary points | 23, every 10 km; nearest GTSM point ≤ 11.3 km; all wet (EMODnet −9 to −50 m LAT) |
| Boundary M2 amplitude | 2.01 m at 51.10 °N (Dunkirk side) down to 0.70 m along 52 °N |
| Boundary missing values | 2,186 of 7.3 million (GTSM as delivered), flagged `missing` |
| Station flags | good ≥ 95.8% at 7 stations; Cadzand 2 good 55.6% / interpolated 44.5%; Brouwershavense Gat 2 good 41.4% / interpolated 49.4% / missing 9.3% |
| Discharge | 2,191 days per station; one Schelle day missing in the source |

## Acceptance checks (spec section 5)

- [x] Opens with `xarray.open_datatree` without warnings (checked with `-W error`).
- [x] IOOS compliance checker: **0 errors** on all four snapshot files. One medium message per
  file remains: the checker supports CF up to 1.9 and does not recognise `CF-1.10`.
- [x] Unit tests cover role exclusivity, the `write_run` guards, a dummy-run round trip (stations
  unchanged afterwards), QC flag precedence and boundary point spacing (`tests/test_master.py`).
- [x] The diagnostic notebook runs headless without errors and plots one week of every station
  and boundary series.

## Deviations from the spec

See `reports/decision_log.md` for details. In short:

1. Zarr format 2 instead of 3: Zarr 3 warns about consolidated metadata.
2. The NetCDF snapshot is one flat file per group, checked against cf:1.9 (checker limits).
3. Extra variables beyond the schema: `rws_status` (stations), `source_quality_code`
   (discharge), `water_level_qc` (boundary) and boundary provenance coordinates.
4. Discharge timestamps stay at the delivered instant (23:00 UTC the day before the UTC+1 day).

## Open questions for the owner

1. **GTSM → NAP**: confirm the single constant offset (−0.096 m) derived from gauges.
2. **Station roles**: all gauges are validation; should any act as forcing (nesting checks)?
3. **Estimated gauge values**: Cadzand 2 and Brouwershavense Gat 2 are mostly RWS estimates;
   use them for validation (flagged) or not?
4. **Unchecked RWS data**: 21% of gauge values (mostly the last 15 months) are not yet
   validated by RWS (`rws_status`); fetch again later or accept?
5. **Boundary line** stays provisional until the Phase 4 grid exists.
6. Still open from Phase 1: FES2014 vs FES2022, vaklodingen licence, DVC remote, D-Flow FM.
