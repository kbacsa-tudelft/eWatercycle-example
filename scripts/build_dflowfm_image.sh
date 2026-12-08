#!/usr/bin/env bash
# Build the D-Flow FM grpc4bmi image from Deltares/Delft3D source (decision log 2026-12-08).
# Meant for the VM: several hours on first build and about 40 GB of Docker disk.
#
#   scripts/build_dflowfm_image.sh            # all four images, then checks
#
# Images, each built on the previous one (Deltares' recipes, run unmodified):
#   1. localhost/buildtools:oneapi-<v>                ci/dockerfiles/linux/buildtools.Dockerfile
#   2. localhost/third-party-libs:oneapi-<v>-ifx-Release   ci/dockerfiles/linux/third-party-libs.Dockerfile
#   3. localhost/delft3d-<config>:<tag>              doc/delft3d.Dockerfile (Conan deps from source)
#   4. localhost/dflowfm-grpc4bmi:<tag>              environment/Dockerfile.dflowfm (ours)
# Deltares' registry (containers.deltares.nl) is not used: almalinux:8 from Docker Hub is the base.
#
# Settings (environment variables): DELFT3D_TAG, DELFT3D_CONFIG (dflowfm or fm-suite),
# INTEL_ONEAPI_VERSION, DELFT3D_SRC (clone folder), BUILD_LOGS (log folder).
set -euo pipefail

TAG=${DELFT3D_TAG:-DIMRset_2027.01}
CONFIG=${DELFT3D_CONFIG:-dflowfm}
ONEAPI=${INTEL_ONEAPI_VERSION:-2024}
SRC=${DELFT3D_SRC:-$HOME/delft3d-src/$TAG}
LOGS=${BUILD_LOGS:-$HOME/delft3d-src/logs-$TAG-$(date +%Y%m%d-%H%M)}
REPO_ROOT=$(cd "$(dirname "$0")/.." && pwd)

BASE=almalinux:8
SYNTAX=docker/dockerfile:1.4  # Deltares' files name a proxy of this on their own registry
BUILDTOOLS=localhost/buildtools
THIRDPARTY=localhost/third-party-libs
THIRDPARTY_TAG=oneapi-$ONEAPI-ifx-Release
ENGINE=localhost/delft3d-$CONFIG:$TAG
IMAGE=localhost/dflowfm-grpc4bmi:$TAG

export DOCKER_BUILDKIT=1
mkdir -p "$LOGS"
echo "logs: $LOGS"

if [[ ! -d $SRC/.git ]]; then
    git clone --depth 1 --branch "$TAG" https://github.com/Deltares/Delft3D.git "$SRC"
fi
COMMIT=$(git -C "$SRC" rev-parse HEAD)

# Deltares' .dockerignore drops all *.dll, but at DIMRset_2027.01 the dflowfm_kernel unit-test
# target copies third_party_open/pthreads/bin/x64/msvcr100.dll on every platform, so the build
# fails at the very end (first VM build, 2026-12-08). BuildKit reads <Dockerfile>.dockerignore
# before the root one: same rules, minus the *.dll line, for doc/delft3d.Dockerfile only.
grep -v '^\*\*/\*\.dll' "$SRC/.dockerignore" >"$SRC/doc/delft3d.Dockerfile.dockerignore"

step() {  # step <name> <command...>: run, log, time
    local name=$1 start
    shift
    start=$(date +%s)
    echo "== $name"
    "$@" 2>&1 | tee "$LOGS/$name.log"
    echo "$name $(($(date +%s) - start)) s" | tee -a "$LOGS/timings.txt"
}

step 1-buildtools docker build "$SRC" \
    -f "$SRC/ci/dockerfiles/linux/buildtools.Dockerfile" \
    -t "$BUILDTOOLS:oneapi-$ONEAPI" \
    --build-arg BUILDKIT_SYNTAX=$SYNTAX \
    --build-arg BASE_IMAGE_URL=$BASE \
    --build-arg INTEL_ONEAPI_VERSION="$ONEAPI"

step 2-third-party-libs docker build "$SRC" \
    -f "$SRC/ci/dockerfiles/linux/third-party-libs.Dockerfile" \
    -t "$THIRDPARTY:$THIRDPARTY_TAG" \
    --build-arg BUILDKIT_SYNTAX=$SYNTAX \
    --build-arg BUILDTOOLS_IMAGE_URL=$BUILDTOOLS \
    --build-arg INTEL_ONEAPI_VERSION="$ONEAPI" \
    --build-arg INTEL_FORTRAN_COMPILER=ifx \
    --build-arg DEBUG=0

step 3-delft3d docker build "$SRC" \
    -f "$SRC/doc/delft3d.Dockerfile" \
    -t "$ENGINE" \
    --build-arg THIRDPARTYLIBS_IMAGE_URL=$THIRDPARTY \
    --build-arg BASE_TAG="$THIRDPARTY_TAG" \
    --build-arg BASE_IMAGE_URL=$BASE \
    --build-arg INTEL_ONEAPI_VERSION="$ONEAPI" \
    --build-arg INTEL_FORTRAN_COMPILER=ifx \
    --build-arg BUILD_TYPE=Release \
    --build-arg CONFIGURATION="$CONFIG"

step 4-dflowfm-grpc4bmi docker build "$REPO_ROOT" \
    -f "$REPO_ROOT/environment/Dockerfile.dflowfm" \
    -t "$IMAGE" \
    --build-arg ENGINE_IMAGE="$ENGINE" \
    --build-arg TOOLCHAIN_IMAGE="$THIRDPARTY:$THIRDPARTY_TAG" \
    --build-arg DELFT3D_TAG="$TAG" \
    --build-arg DELFT3D_COMMIT="$COMMIT" \
    --build-arg INTEL_ONEAPI_VERSION="$ONEAPI"

echo "== checks"
docker run --rm --entrypoint bash "$IMAGE" -c '
    set -e
    ls -l /delft3d/bin/dflowfm /delft3d/lib/libdflowfm.so
    if ldd /delft3d/lib/libdflowfm.so /delft3d/bin/dflowfm | grep "not found"; then
        echo "missing libraries"; exit 1
    fi
    dflowfm --version || echo "(dflowfm --version returned $?)"
    python3.12 -c "import dflowfm_bmi; print(dflowfm_bmi.DflowfmBmi().get_component_name())"
' 2>&1 | tee "$LOGS/checks.log"

{
    echo "delft3d_tag: $TAG"
    echo "delft3d_commit: $COMMIT"
    echo "configuration: $CONFIG"
    echo "intel_oneapi: $ONEAPI (ifx)"
    echo "image: $IMAGE"
    echo "image_id: $(docker image inspect --format '{{.Id}}' "$IMAGE")"
    echo "sizes:"
    docker image ls --format '  {{.Repository}}:{{.Tag}} {{.Size}}' \
        | grep -E "buildtools|third-party-libs|delft3d-|dflowfm-grpc4bmi"
    echo "timings:"
    sed 's/^/  /' "$LOGS/timings.txt"
    echo "docker disk:"
    docker system df | sed 's/^/  /'
} | tee "$LOGS/build_info.txt"

echo "done. To free the build cache: docker builder prune"
echo "To publish (owner): docker tag $IMAGE ghcr.io/<org>/dflowfm-grpc4bmi:$TAG && docker push ..."
