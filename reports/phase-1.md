# Phase 1 report: open datasets

Date: 2026-11-30 · Machine: personal computer (Fedora Linux 43) · Period: 2018-01-01 to
2023-12-31 (spec default) · Provisional domain: 2.5–4.5 °E, 51.0–52.0 °N (`ingest/common.py`)

## What was done

- One ingest module per source in `src/zeeland/ingest/` (`python -m zeeland.ingest.<source>`),
  each writing to `data/raw/<source>/` with a `SOURCE.md` (origin, retrieval date, licence,
  citation, units, datum, time zone).
- Downloads are idempotent: every file's SHA-256 goes into `checksums.json` in its folder and
  matching files are skipped. Credentials come only from environment variables (`CDSAPI_URL`,
  `CDSAPI_KEY`, `AVISO_USER`, `AVISO_PASSWORD`).
- `reports/data_inventory.md` (`python -m zeeland.ingest.inventory`): files, size, spatial and
  temporal coverage, units, datum and licence per dataset.
- `reports/gauge_coverage.md` and `reports/figures/phase1/gauges/*.png`
  (`python -m zeeland.ingest.gauge_report`): coverage, gaps and raw-series plots per gauge.
- `data/raw/` (6.9 GB, 689 files) is tracked with DVC (`data/raw.dvc`). No DVC remote yet.

## Datasets

| Dataset | Content | Size | Status |
| --- | --- | --- | --- |
| `rws_gauges` | 9 RWS gauges, 10-min water level, cm NAP, MET timestamps as delivered | 27 MB | Complete |
| `waterinfo_be` | Daily discharge Melle (measured) and Schelle (computed), HIC KiWIS | < 1 MB | Complete |
| `era5` | Hourly u10, v10, msl, 0.25°, domain + 1° | 77 MB | Complete |
| `gtsm` | GTSMv3 reanalysis total water level, 10-min, 215 points in domain + 1° | 496 MB | Complete |
| `fes` | FES2014b extrapolated ocean tide, 34 constituents, global 1/16° (archive) | 1,991 MB | Complete |
| `emodnet` | EMODnet DTM 2022, domain ± 0.25°, LAT | 16 MB | Complete |
| `vaklodingen` | 52 RWS vaklodingen tiles, 20 m, all survey years, NAP | 4,271 MB | Complete |
| `ahn` | AHN DTM 0.5 m averaged to 5 m, 408 tiles (219 with land), NAP | 444 MB | Complete |
| `structures` | Oosterscheldekering: 22 values with source quotes, 5 source documents | 50 MB | Complete |

## Checks on the data

- **Gauges:** all 9 stations ≥ 90% coverage (8 at 100%, Brouwershavense Gat 2 at 90.7% with
  three gaps > 1 day in 2021). Share of values measured by RWS (quality code 00): ≥ 95.8% at
  seven stations, but 55.5% at Cadzand 2 and 41.4% at Brouwershavense Gat 2; the rest are RWS
  estimates (code 25) and will be flagged in Phase 2.
- **ERA5:** 52,584 hourly steps (all of 2018–2023), no gaps, duplicates or missing values;
  u10 −17.7 to 24.2 m/s, v10 −19.9 to 22.9 m/s, msl 955.7 to 1049.2 hPa.
- **GTSM:** 315,504 10-min steps (all of 2018–2023), no gaps or duplicates, 215 points;
  −5.42 to 6.25 m (extremes at the French Channel coast, 1.52 °E, 50.27 °N, outside the
  domain proper). 15,085 values (0.02%) are missing as delivered, scattered over 207 points
  (at most 175 per point, 0.06%); they are kept as-is and handled in Phase 2.
- **FES2014:** archive SHA-256 matches AVISO's `.sha256sum`; amplitude in cm, phase in degrees;
  M2 amplitude in the domain 0.70–2.08 m (1.48 m at 3.5 °E, 51.45 °N).
- **Discharge:** Melle daily means include negative values (minimum −17.5 m³/s, tidal influence
  at the gauge); to be QC-flagged in Phase 2, not changed.
- **Vaklodingen:** all 52 files readable; latest survey per tile: 2025 ×37, 2024 ×12, 2020 ×2,
  1957 ×1. The `z` attribute names "geoid"; NAP assumed (RWS convention).
- **Structures:** all 22 quotes found in the downloaded document text.

## Acceptance checks (spec section 4)

- [x] Every dataset is present (GEBCO deliberately not downloaded: EMODnet covers the domain,
  see decision log).
- [x] Gauge records cover ≥ 90% of the period; gaps longer than one day are listed in
  `reports/gauge_coverage.md`.
- [x] Raw-series plots show a clear tidal signal; mean daily range in the Western Scheldt
  rises from 4.04 m (Vlissingen) via 4.38 m (Terneuzen) and 4.66 m (Hansweert) to 5.13 m
  (Bath), in line with the expected 3–5 m (Bath slightly above, as expected for the inner
  estuary).

## Deviations from the spec

See `reports/decision_log.md` for details. In short:

1. FES2014 downloaded instead of FES2022: dfm_tools reads FES2014 but not FES2022.
2. GEBCO not downloaded: EMODnet covers the whole domain.
3. North Sea gauge `brouwersdam.brouwershavensegat.2` instead of
   `brouwershavensche.gat.08`, which has no 10-min water levels for 2018–2023.
4. GTSM global zips are not kept (only their SHA-256); only the domain subset is stored.
5. Both Melle (measured, at the tidal limit) and Schelle (computed, incl. tributaries) discharge
   are kept.

## Open questions for the owner

1. **FES2014 vs FES2022** for the sea boundary (decision log said FES2022; FES2014 is in hand and
   supported by dfm_tools).
2. **Vaklodingen licence** is research-only: confirm before any redistribution of the master
   dataset.
3. **Redistribution terms** still to confirm for RWS gauges, waterinfo.be, EMODnet and AHN.
4. **Gauge estimates:** Cadzand 2 and Brouwershavense Gat 2 are mostly RWS estimates; keep them as
   validation stations (flagged) or demote them?
5. **DVC remote:** VM SSH host and data-disk path.
6. **D-Flow FM** Linux build or container (needed for Phase 4).
