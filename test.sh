#!/usr/bin/env bash
# Test the images that build.sh made for one machine. Needs only Docker.
#
#   ./test.sh raspberrypi5-64
#
# Core never gets internet access here, and never the network of this computer:
# all containers are on internal Docker networks.
set -euo pipefail

cd "$(dirname "$0")"

machine="${1:?usage: test.sh <machine>}"
image="${IMAGE:-power-pilot-core}:${machine}"
official="${BASE_CORE:-ghcr.io/home-assistant/${machine}-homeassistant:$(python3 pins.py core)}"
name="pp-test-$$"

cleanup() {
  docker rm --force "${name}-page" >/dev/null 2>&1 || true
  docker network rm "$name" >/dev/null 2>&1 || true
}
trap cleanup EXIT
docker network create --internal "$name" >/dev/null

echo "== Inside the image"
docker run --rm --name "${name}-pytest" --network "$name" \
  --volume "$PWD/tests/image:/tests:ro" --volume "$PWD/overlay:/overlay:ro" \
  --entrypoint python3 "${image}-test" \
  -P -m pytest -p no:cacheprovider -q /tests

if compgen -G 'fixes/*.patch' >/dev/null; then
  echo "== Our own fixes, with the tests of Home Assistant"
  docker run --rm --name "${name}-fixes" --network "$name" \
    --volume "$PWD:/power-pilot:ro" --entrypoint python3 "${image}-fixes-test" \
    /power-pilot/tests/fixes/upstream.py /power-pilot
fi

echo "== First boot page"
docker run --detach --name "${name}-page" --network "$name" "${image}-landingpage" >/dev/null
docker run --rm --name "${name}-check" --network "$name" \
  --volume "$PWD/tests/boot:/test:ro" --entrypoint python3 "$image" \
  -P /test/page_test.py "http://${name}-page"
labels="$(docker inspect --format \
  '{{index .Config.Labels "io.hass.type"}} {{index .Config.Labels "io.hass.version"}} {{index .Config.Labels "io.hass.machine"}}' \
  "${image}-landingpage")"
if [[ "$labels" != "landingpage landingpage ${machine}" ]]; then
  echo "wrong labels on the first boot page: ${labels}" >&2
  exit 1
fi

echo "== Start as a user"
python3 tests/boot/boot_test.py "$image" "$official"
