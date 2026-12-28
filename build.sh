#!/usr/bin/env bash
# Build the Core image and the first boot page of one machine, into local Docker.
#
#   ./build.sh raspberrypi5-64
#
# Expects the files of our frontend release in dist/. Makes these images:
#   $IMAGE:<machine>              Power Pilot Core
#   $IMAGE:<machine>-landingpage  the first boot page
#   $IMAGE:<machine>-test         Core plus pytest, never published
#   $IMAGE:<machine>-fixes-test   the tests of Home Assistant for our own fixes,
#                                 only when there are fixes, never published
#
# Optional variables:
#   IMAGE             local name, default power-pilot-core
#   BASE_CORE, BASE_LANDINGPAGE
#                     exact official images, the workflow passes checked digests
#   OUT               folder for OCI archives, the files that are published
#   GATE_OPTIONS      --skip-frontend-names to try the official frontend
set -euo pipefail

cd "$(dirname "$0")"

machine="${1:?usage: build.sh <machine>}"
image="${IMAGE:-power-pilot-core}"
arch="$(python3 pins.py arch "$machine")"
version="$(python3 pins.py version)"
# The Supervisor has another name for one of the two
arch_label="${arch/arm64/aarch64}"
official="ghcr.io/home-assistant/${machine}-homeassistant"

build() { # <tag> <dockerfile> <options...>
  local tag="$1" file="$2"
  shift 2
  local output=(--load)
  if [[ -n "${OUT:-}" && "$tag" != *-test ]]; then
    mkdir -p "$OUT"
    output+=(--output "type=oci,dest=${OUT}/${tag}.tar")
  fi
  docker buildx build \
    --platform "linux/${arch}" \
    --provenance=false \
    --file "$file" \
    --tag "${image}:${tag}" \
    "${output[@]}" \
    "$@" .
  if [[ ${#output[@]} -gt 1 ]]; then
    check_same "$tag"
  fi
}

# The archive that is published must be the image that is loaded and tested
check_same() { # <tag>
  local loaded archive
  loaded="$(docker image inspect --format '{{json .RootFS.Layers}}' "${image}:$1")"
  archive="$(python3 ci/archive_layers.py "${OUT}/$1.tar")"
  if [[ "$loaded" != "$archive" ]]; then
    echo "${OUT}/$1.tar is not the image that was loaded" >&2
    exit 1
  fi
}

# The tests and tools of Home Assistant are not in its image. Take them from the
# source, with our fixes.
prepare_source() { # <folder>
  local tag
  tag="refs/tags/$(python3 pins.py core)"
  rm -rf "$1"
  mkdir -p "$1"
  export GIT_INDEX_FILE="$PWD/$1.index"
  git -C work read-tree "$tag"
  git -C work apply --cached "$PWD"/fixes/*.patch
  git -C work checkout-index --all --prefix="$PWD/$1/"
  rm "$GIT_INDEX_FILE"
  unset GIT_INDEX_FILE
  # The code comes from the image, that is what is tested
  rm -rf "$1/homeassistant" "$1/.dockerignore"
}

core=(
  --build-arg "BUILD_FROM=${BASE_CORE:-${official}:$(python3 pins.py core)}"
  --build-arg "BUILD_VERSION=${version}"
  --build-arg "GATE_OPTIONS=${GATE_OPTIONS:-}"
)
# Also without fixes: the first one can be in work/ and not saved yet
if [[ -e work ]] || compgen -G 'fixes/*.patch' >/dev/null; then
  ./fixes.sh check
fi
if compgen -G 'fixes/*.patch' >/dev/null; then
  prepare_source out/source
  build "${machine}-fixes-test" Dockerfile --target fixes-test \
    --build-context source=out/source "${core[@]}"
fi
build "$machine" Dockerfile "${core[@]}"
build "${machine}-test" Dockerfile --target test "${core[@]}"
build "${machine}-landingpage" landingpage/Dockerfile \
  --build-arg "BUILD_FROM=${BASE_LANDINGPAGE:-${official}:landingpage-$(python3 pins.py landingpage)}" \
  --build-arg "BUILD_ARCH=${arch_label}" \
  --build-arg "BUILD_MACHINE=${machine}"
