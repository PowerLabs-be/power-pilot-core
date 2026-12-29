#!/usr/bin/env bash
# Push the tested image files of one machine to ghcr.io and sign them.
#
#   GH_TOKEN=... ci/publish.sh raspberrypi5-64 2026.12.4 <folder>
#
# A version tag never changes: when it exists with other content, this stops.
# Then raise "rebuild" in pins.json. The first boot page has one moving tag.
set -euo pipefail

machine="${1:?}"
version="${2:?}"
folder="${3:?}"
# Image names are lowercase, the name of the organization is not
owner="${GITHUB_REPOSITORY_OWNER,,}"
registry="${REGISTRY:-ghcr.io}"
tmp="$(mktemp -d)"
trap 'rm -rf "$tmp"' EXIT
image="${registry}/${owner}/${machine}-power-pilot-core"

login() { # <command...>
  "$@" login "$registry" --username "$GITHUB_ACTOR" --password-stdin <<<"$GH_TOKEN"
}
login skopeo
login cosign

label() { # <address> <label>
  skopeo inspect --config "$1" | jq -er --arg label "$2" '.config.Labels[$label]'
}

publish() { # <file> <tag>
  local source="oci-archive:$1" target="docker://${image}:$2" digest current
  # The Supervisor takes the label for the installed version. When it differs
  # from the tag, the next start asks for an image that does not exist.
  if [[ "$(label "$source" io.hass.version)" != "$2" ||
    "$(label "$source" io.hass.machine)" != "$machine" ]]; then
    echo "::error::The labels of $1 do not match ${image}:$2"
    exit 1
  fi
  digest="$(skopeo manifest-digest <(skopeo inspect --raw "$source"))"
  # The raw text, because what is there can also be a list of images for several
  # processors, and then skopeo looks for the one of this computer
  if skopeo inspect --raw "$target" >"$tmp/there" 2>"$tmp/error"; then
    current="$(skopeo manifest-digest "$tmp/there")"
  elif grep -q "manifest unknown" "$tmp/error"; then
    # Only a clear "not there" is a reason to push, a registry with a problem is not
    current=""
  else
    echo "::error::Can't see if ${image}:$2 exists: $(<"$tmp/error")"
    exit 1
  fi
  if [[ -n "$current" && "$current" != "$digest" && "$2" != landingpage ]]; then
    echo "::error::${image}:$2 exists with other content. Raise \"rebuild\" in pins.json."
    exit 1
  fi
  if [[ "$current" != "$digest" ]]; then
    skopeo copy --preserve-digests "$source" "$target"
  fi
  cosign sign --yes "${image}@${digest}"
  echo "- \`${image}:$2\` \`${digest}\`" >>"$GITHUB_STEP_SUMMARY"
}

publish "${folder}/${machine}.tar" "$version"
publish "${folder}/${machine}-landingpage.tar" landingpage
