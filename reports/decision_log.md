# Decision log

Newest first.

| Date | Decision | Reason | Alternatives considered | Decided by |
| --- | --- | --- | --- | --- |
| 2026-11-27 | Build ESMF v8.9.1 + esmpy from source in the venv (`scripts/build_esmf.sh`) | ewatercycle 2.6.0 imports esmvaltool -> esmf_regrid -> esmpy at `import ewatercycle.models`; esmpy is conda-only. Spec section 6 assumption (venv works without ESMValCore) is false | Conda env via micromamba (eWaterCycle's official route); stub esmpy | Owner |
| 2026-11-27 | Install `esmvaltool` 2.15 via pip | Required for `import ewatercycle.models` (see above) | Conda env | Agent |
| 2026-11-27 | `environment/build-constraints.txt` caps setuptools<81 at build time | `paegan` (ewatercycle -> pyoos -> paegan) has only a setup.py sdist importing `pkg_resources`, removed in setuptools 81 | Fork/patch pyoos | Agent |
| 2026-11-27 | Use `rws-ddlpy` (import name `ddlpy`) instead of `ddlpy` | ddlpy was renamed on PyPI; same Deltares repository. `rws-waterinfo` (third-party wrapper of the same ddapi20 API) kept as fallback | `rws-waterinfo` | Agent, owner informed |
| 2026-11-27 | Python 3.12 instead of 3.11 | ewatercycle 2.6.0 requires Python >=3.12; spec allows 3.11+ | Older ewatercycle | Agent |
| 2026-11-27 | ESCALATION: no D-Flow FM Linux build or container available | Blocks Phase 4 Stages A–C | Build from Deltares/Delft3D source; Deltares container | Agent, owner to provide |
| 2026-11-27 | ESCALATION: no AVISO (FES2022) account and no Copernicus CDS API key | FES2022, ERA5 and GTSM downloads blocked; ingest modules written and tested with mocks only | — | Agent, owner to provide |
| 2026-11-27 | Git ignores `data/raw/` and `data/master/` rather than all of `data/` | Lets the DVC pointer files `data/raw.dvc` and `data/master.dvc` live in Git | Ignore `data/` and keep `.dvc` files elsewhere | Agent |
| 2026-11-27 | Repository root is `zeeland-tides/`, next to the original spec; spec copied to `docs/spec.md` | Matches the spec layout | Use the existing folder as root | Agent |
| 2026-11-27 | Private GitHub repository + GHCR for images | Owner choice | GitLab (TU Delft) | Owner |
| 2026-11-27 | Sea boundary: FES2022 constituents first; GTSM later for surge | Cleanest for tide-only calibration | GTSM, TPXO | Owner |
| 2026-11-27 | Python venv + pip, no conda | ESMValCore not needed (forcing built with dfm_tools) | conda env | Spec section 6 |
