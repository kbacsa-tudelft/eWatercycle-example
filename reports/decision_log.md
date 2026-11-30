# Decision log

Newest first.

| Date | Decision | Reason | Alternatives considered | Decided by |
| --- | --- | --- | --- | --- |
| 2026-11-30 | OWNER QUESTION: vaklodingen licence is research-only ('can be used freely for research purposes provided that the following source is acknowledged: Rijkswaterstaat') | Spec section 1: terms limiting redistribution go to the owner. Data downloaded for research use; any redistribution of the master dataset (which will contain interpolated vaklodingen bed levels) needs owner confirmation | — | Agent, owner to decide |
| 2026-11-30 | Vaklodingen: download whole tile files (52 tiles, all survey years, 4.3 GB) | Needed to fill gaps in the latest survey from earlier ones; within the raw-data budget | Only the most recent time slice per tile via OPeNDAP | Agent |
| 2026-11-30 | AHN 5 m via PDOK WCS `dtm_05m` with server-side `scaleFactor=0.1`, `interpolation=AVERAGE` | `dtm_05m` is 0.5 m, not 5 m; AVERAGE is closer to the true 5 m block mean than the default NEAREST (5.6 vs 9.4 cm mean abs. difference on a test tile) | 0.5 m download (hundreds of GB) | Agent |
| 2026-11-30 | No GEBCO download | EMODnet DTM 2022 covers the model domain + 0.25 degree without gaps (0 NaN); spec uses GEBCO only beyond EMODnet coverage | GEBCO 2024 subset | Agent |
| 2026-11-30 | Download both Melle (measured, tidal limit) and Schelle (computed total incl. tributaries) daily discharge from HIC KiWIS `hicws.vlaanderen.be`, datasource 4 | Spec's waterinfo.be route has no Scheldt discharge; HIC is the Flemish source. Choice of boundary series deferred to Phase 4 (tributaries enter downstream of Ghent) | Melle only | Agent |
| 2026-11-30 | North Sea gauge `brouwersdam.brouwershavensegat.2` instead of `brouwershavensche.gat.08` | `brouwershavensche.gat.08` returns no 10-min water levels for 2018-2023; `.2` has data throughout and lies seaward of the Brouwersdam | `brouwersdam.brouwershavensegat.8` (has data, but further into the gat) | Agent |
| 2026-11-30 | GTSM raw zips are not kept: each monthly global zip (~249 MB) is cut to the Zeeland/North Sea points, then deleted; request, checksum and retrieval date go in `SOURCE.md` | Saves ~18 GB of global data no run uses; the data can be downloaded again from the CDS | Keep all zips in `data/raw/` under DVC (spec section 3) | Owner |
| 2026-11-30 | GTSM at 10-min resolution for 2018-2023 (~18 GB download) | Matches gauge data and the 10-min BMI exchange interval | Hourly (~3 GB) | Owner |
| 2026-11-27 | Build ESMF v8.9.1 + esmpy from source in the venv (`scripts/build_esmf.sh`) | ewatercycle 2.6.0 imports esmvaltool -> esmf_regrid -> esmpy at `import ewatercycle.models`; esmpy is conda-only. Spec section 6 assumption (venv works without ESMValCore) is false | Conda env via micromamba (eWaterCycle's official route); stub esmpy | Owner |
| 2026-11-27 | Install `esmvaltool` 2.15 via pip | Required for `import ewatercycle.models` (see above) | Conda env | Agent |
| 2026-11-27 | `environment/build-constraints.txt` caps setuptools<81 at build time | `paegan` (ewatercycle -> pyoos -> paegan) has only a setup.py sdist importing `pkg_resources`, removed in setuptools 81 | Fork/patch pyoos | Agent |
| 2026-11-27 | Use `rws-ddlpy` (import name `ddlpy`) instead of `ddlpy` | ddlpy was renamed on PyPI; same Deltares repository. `rws-waterinfo` (third-party wrapper of the same ddapi20 API) kept as fallback | `rws-waterinfo` | Agent, owner informed |
| 2026-11-27 | Python 3.12 instead of 3.11 | ewatercycle 2.6.0 requires Python >=3.12; spec allows 3.11+ | Older ewatercycle | Agent |
| 2026-11-27 | ESCALATION: no D-Flow FM Linux build or container available | Blocks Phase 4 Stages A–C | Build from Deltares/Delft3D source; Deltares container | Agent, owner to provide |
| 2026-11-27 | RESOLVED: Copernicus CDS access works (ERA5 and GTSM licences accepted; key in `CDSAPI_URL`/`CDSAPI_KEY` env vars) | Tested: 1-hour ERA5 MSLP download; GTSM job accepted. GTSM = `sis-water-level-change-timeseries-cmip6`, experiment `reanalysis`, version `v3`, covers 1950-2024 (full default period). The low-level `ecmwf.datastores.Client` must get url/key passed explicitly (it reads `ECMWF_DATASTORES_*`, not `CDSAPI_*`) | — | Owner, agent verified |
| 2026-11-27 | ESCALATION: no AVISO (FES) account yet | FES downloads blocked. Note: dfm_tools 0.48.0 supports FES2014 but not FES2022 | GTSMv4.1 constituents via OPeNDAP as stopgap | Agent, owner to provide |
| 2026-11-27 | Git ignores `data/raw/` and `data/master/` rather than all of `data/` | Lets the DVC pointer files `data/raw.dvc` and `data/master.dvc` live in Git | Ignore `data/` and keep `.dvc` files elsewhere | Agent |
| 2026-11-27 | Repository root is `zeeland-tides/`, next to the original spec; spec copied to `docs/spec.md` | Matches the spec layout | Use the existing folder as root | Agent |
| 2026-11-27 | Private GitHub repository + GHCR for images | Owner choice | GitLab (TU Delft) | Owner |
| 2026-11-27 | Sea boundary: FES2022 constituents first; GTSM later for surge | Cleanest for tide-only calibration | GTSM, TPXO | Owner |
| 2026-11-27 | Python venv + pip, no conda | ESMValCore not needed (forcing built with dfm_tools) | conda env | Spec section 6 |
