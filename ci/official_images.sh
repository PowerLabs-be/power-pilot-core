#!/usr/bin/env bash
# Find the official images in pins.json, check that Home Assistant's own
# workflows signed them, and print their exact address for build.sh.
#
#   ci/official_images.sh raspberrypi5-64 >>"$GITHUB_ENV"
set -euo pipefail

cd "$(dirname "$0")/.."

machine="${1:?usage: official_images.sh <machine>}"
image="ghcr.io/home-assistant/${machine}-homeassistant"

verified() { # <tag> <repository that built it>
  local digest
  digest="$(docker buildx imagetools inspect "${image}:$1" --format '{{.Manifest.Digest}}')"
  [[ "$digest" =~ ^sha256:[0-9a-f]{64}$ ]]
  cosign verify \
    --certificate-identity-regexp "^https://github\.com/home-assistant/$2/\.github/workflows/" \
    --certificate-oidc-issuer https://token.actions.githubusercontent.com \
    "${image}@${digest}" >/dev/null
  echo "${image}:$1@${digest}"
}

core="$(verified "$(python3 pins.py core)" core)"
page="$(verified "landingpage-$(python3 pins.py landingpage)" landingpage)"
echo "BASE_CORE=${core}"
echo "BASE_LANDINGPAGE=${page}"
