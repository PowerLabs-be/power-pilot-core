#!/usr/bin/env bash
# Stop when this version was published before and the image would change now.
# Devices that have the version would never get the change. The workflow Build
# makes the tag pp-<version> for every version that it publishes.
set -euo pipefail

cd "$(dirname "$0")/.."

version="$(python3 pins.py version)"
# Everything that the images are made of
image=(Dockerfile NOTICE fixes landingpage overlay pins.json transform)

published="$(git ls-remote origin "refs/tags/pp-$version")"
if [[ -z "$published" ]]; then
  echo "$version is not published yet"
  exit 0
fi
git fetch --quiet --depth 1 origin "refs/tags/pp-$version"
changed="$(git diff --name-only FETCH_HEAD HEAD -- "${image[@]}")"
if [[ -n "$changed" ]]; then
  echo "$changed"
  echo "::error::$version is published already, and this changes it. Raise \"rebuild\" in pins.json."
  exit 1
fi
echo "Nothing changes in $version"
