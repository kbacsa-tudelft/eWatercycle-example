#!/usr/bin/env bash
# Build ESMF (no MPI, with NetCDF) and install esmpy into the active venv.
# Needed because ewatercycle imports esmvaltool -> esmf_regrid -> esmpy, and esmpy is not on PyPI.
# System prerequisites: gcc, g++, gfortran, make, cmake (ESMF's bundled PIO), netcdf-devel,
# netcdf-fortran-devel.
set -euo pipefail

ESMF_VERSION="${ESMF_VERSION:-v8.9.1}"
PREFIX="${ESMF_PREFIX:-$HOME/.local/esmf-${ESMF_VERSION#v}}"
SRC="$PREFIX/src"

if [ -z "${VIRTUAL_ENV:-}" ]; then
  echo "ERROR: activate the project venv first." >&2
  exit 1
fi

missing=""
for tool in gcc g++ gfortran make cmake nc-config nf-config; do
  command -v "$tool" >/dev/null || missing="$missing $tool"
done
if [ -n "$missing" ]; then
  echo "ERROR: missing build tools:$missing (see the prerequisites at the top of this script)" >&2
  exit 1
fi

mkfile="$(find "$PREFIX/lib" -name esmf.mk 2>/dev/null | head -1 || true)"
if [ -z "$mkfile" ]; then
  [ -d "$SRC/.git" ] ||
    git clone --depth 1 --branch "$ESMF_VERSION" https://github.com/esmf-org/esmf.git "$SRC"
  export ESMF_DIR="$SRC"
  export ESMF_INSTALL_PREFIX="$PREFIX"
  export ESMF_COMPILER=gfortran
  export ESMF_COMM=mpiuni
  export ESMF_NETCDF=nc-config
  # Fortran netcdf.mod location differs per distro (Fedora: /usr/lib64/gfortran/modules)
  export ESMF_F90COMPILEPATHS="$(nf-config --fflags)"
  export ESMF_BOPT=O
  make -C "$SRC" -j"$(nproc)" lib
  make -C "$SRC" install
  mkfile="$(find "$PREFIX/lib" -name esmf.mk | head -1)"
fi
echo "ESMFMKFILE=$mkfile"

export ESMFMKFILE="$mkfile"
pip install "$PREFIX/src/src/addon/esmpy"

# esmpy reads ESMFMKFILE at import time; set it whenever the venv is activated
grep -q "ESMFMKFILE" "$VIRTUAL_ENV/bin/activate" ||
  echo "export ESMFMKFILE=\"$mkfile\"" >> "$VIRTUAL_ENV/bin/activate"
