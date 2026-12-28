#!/usr/bin/env bash
# Try a throwaway fix and a throwaway integration of our own, in a copy of this
# repository. fixes/ is empty most of the time, so nothing else would notice
# that adding a fix no longer works.
#
#   tests/fixes/throwaway.sh raspberrypi5-64
#
# Expects the files of our frontend release in dist/, like build.sh.
set -euo pipefail

cd "$(dirname "$0")/../.."

machine="${1:?usage: throwaway.sh <machine>}"
copy="$PWD/out/throwaway"
rm -rf "$copy"
mkdir -p "$copy/dist"
git ls-files -z --cached --others --exclude-standard | tar -cf - --null -T - | tar -xf - -C "$copy"
rm -f "$copy"/fixes/*.patch
cp -R tests/fixes/throwaway/. "$copy/"
ln dist/*.whl dist/*.tar.gz "$copy/dist/"
cd "$copy"
export IMAGE="${IMAGE:-power-pilot-core}-throwaway"

./fixes.sh open
components=work/homeassistant/components
# Code, with a test like Home Assistant has them
echo 'THROWAWAY: Final = True' >>"$components/sun/const.py"
cat >work/tests/components/sun/test_throwaway.py <<'END'
"""Test the throwaway fix."""

from homeassistant.components.sun.const import THROWAWAY


def test_throwaway() -> None:
    """Test it."""
    assert THROWAWAY
END
# A text
python3 - "$components/sun/strings.json" <<'END'
import json, sys
with open(sys.argv[1], encoding="utf-8") as file:
    data = json.load(file)
data["config"]["step"]["user"]["description"] = "Throwaway text of Home Assistant"
with open(sys.argv[1], "w", encoding="utf-8") as file:
    json.dump(data, file, ensure_ascii=False, indent=2)
END
# Another version of a library
for file in "$components/feedreader/manifest.json" work/requirements_all.txt; do
  sed 's/feedparser==[0-9.]*/feedparser==6.0.11/' "$file" >new
  mv new "$file"
done
git -C work add .
git -C work -c user.name=Test -c user.email=test@example.com commit --quiet \
  --message "Throwaway fix"
# Nothing is saved yet. Without this, an image without the fix looks fine.
if message="$(./build.sh "$machine" 2>&1)" || [[ "$message" != *"To keep them: ./fixes.sh save"* ]]; then
  echo "build.sh does not say that the fix is not saved: $message" >&2
  exit 1
fi
./fixes.sh save

./build.sh "$machine"
./test.sh "$machine"
