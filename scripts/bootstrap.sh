#!/usr/bin/env bash
# Set up this repository on any machine (personal computer or VM). Spec section 3.
set -euo pipefail
cd "$(dirname "$0")/.."

PYTHON="${PYTHON:-python3.12}"

# 1. Docker must run without root
if ! docker info >/dev/null 2>&1; then
  echo "ERROR: 'docker info' failed. Install Docker and allow this user to run it without sudo." >&2
  exit 1
fi

# 2. venv + pinned packages
[ -d .venv ] || "$PYTHON" -m venv .venv
# shellcheck disable=SC1091
source .venv/bin/activate
pip install --upgrade pip
# paegan (via ewatercycle -> pyoos) needs setuptools<81 to build
pip install --build-constraint environment/build-constraints.txt -r environment/requirements.lock
pip install -e . --no-deps
# esmpy is not on PyPI: build ESMF from source (needs gfortran + NetCDF dev packages)
./scripts/build_esmf.sh
export ESMFMKFILE="$(grep -oP 'ESMFMKFILE="\K[^"]+' .venv/bin/activate)"

# 3. Data from the DVC remote (skipped until a remote is configured)
if dvc remote list 2>/dev/null | grep -q .; then
  dvc pull
else
  echo "NOTE: no DVC remote configured; skipping 'dvc pull'."
fi

# 3b. D-Flow FM image, pinned by digest (built by scripts/build_dflowfm_image.sh). The GHCR
# package is private: log in first with `docker login ghcr.io` (token with read:packages).
DFLOWFM_IMAGE="$(cat environment/dflowfm.image)"
if ! docker pull "$DFLOWFM_IMAGE"; then
  echo "NOTE: could not pull $DFLOWFM_IMAGE (not logged in to ghcr.io?)." >&2
  echo "      Log in, or build it locally with scripts/build_dflowfm_image.sh." >&2
fi

# 4. eWaterCycle configuration (Docker engine, project-local data dirs)
CFG_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/ewatercycle"
mkdir -p "$CFG_DIR"
cat > "$CFG_DIR/ewatercycle.yaml" <<YAML
container_engine: docker
output_dir: $PWD/runs
parameterset_dir: $PWD/model
parameter_sets: {}
YAML
echo "Wrote $CFG_DIR/ewatercycle.yaml"

# 5. Pre-commit hooks
pre-commit install
echo "Bootstrap complete."
