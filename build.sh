#!/usr/bin/env bash
# Build the Core image and the first boot page of one machine, into local Docker.
#
#   ./build.sh raspberrypi5-64
#
# Expects the files of our frontend release in dist/. Makes these images:
#   $IMAGE:<machine>              Power Pilot Core
#   $IMAGE:<machine>-landingpage  the first boot page
#   $IMAGE:<machine>-test         Core plus pytest, never published
#
# Optional variables:
#   IMAGE             local name, default power-pilot-core
#   BASE_CORE, BASE_LANDINGPAGE
#                     exact official images, the workflow passes checked digests
#   OUT               folder for OCI archives. What is loaded into Docker and
#                     tested then comes from the same file that is published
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
    output=(--output "type=oci,dest=${OUT}/${tag}.tar,name=docker.io/library/${image}:${tag}")
  fi
  docker buildx build \
    --platform "linux/${arch}" \
    --provenance=false \
    --file "$file" \
    --tag "${image}:${tag}" \
    "${output[@]}" \
    "$@" .
  if [[ "${output[0]}" == --output ]]; then
    docker load --input "${OUT}/${tag}.tar"
  fi
}

core=(
  --build-arg "BUILD_FROM=${BASE_CORE:-${official}:$(python3 pins.py core)}"
  --build-arg "BUILD_VERSION=${version}"
  --build-arg "GATE_OPTIONS=${GATE_OPTIONS:-}"
)
build "$machine" Dockerfile "${core[@]}"
build "${machine}-test" Dockerfile --target test "${core[@]}"
build "${machine}-landingpage" landingpage/Dockerfile \
  --build-arg "BUILD_FROM=${BASE_LANDINGPAGE:-${official}:landingpage-$(python3 pins.py landingpage)}" \
  --build-arg "BUILD_ARCH=${arch_label}" \
  --build-arg "BUILD_MACHINE=${machine}"
