#!/usr/bin/env python3
"""Compare pins.json with what Home Assistant released to its users.

Prints the text for an issue when there is something newer, nothing otherwise.
"""

import json
from pathlib import Path
import subprocess
import sys
from urllib.request import Request, urlopen

ROOT = Path(__file__).parent.parent
VERSIONS = "https://version.home-assistant.io/stable.json"
CORE = "https://raw.githubusercontent.com/home-assistant/core"
LANDINGPAGE = "https://api.github.com/repos/home-assistant/landingpage/releases/latest"


def number(version: str) -> tuple[int, ...]:
    """Return a version for comparing."""
    return tuple(int(part) for part in version.split("."))


def get(url: str) -> dict:
    """Download JSON."""
    # The version server refuses the default name of urllib
    request = Request(url, headers={"User-Agent": "version-check"})
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def check_fixes(core: str) -> str:
    """Return how our own fixes fit on a version, one per line."""
    if not list(ROOT.glob("fixes/*.patch")):
        return ""
    command = [ROOT / "fixes.sh", "check", core]
    result = subprocess.run(command, check=False, stdout=subprocess.PIPE, text=True)
    return result.stdout.strip() or "The check of our fixes failed, see the log"


def describe(
    pins: dict, core: str, frontend: str, landingpage: str, fixes: str = ""
) -> str:
    """Return the steps to take, or nothing."""
    core_is_new = number(core) > number(pins["core"])
    page_is_new = number(landingpage) > number(pins["landingpage"])
    if not (core_is_new or page_is_new):
        return ""
    steps = []
    if core_is_new:
        ours = pins["frontend"].partition("+")[0]
        if frontend != ours:
            steps.append(
                f"Frontend: publish `{frontend}+pp1` in power-pilot-frontend "
                f"(now `{pins['frontend']}`)."
            )
        if fixes:
            steps.append(
                f"Our own fixes: `./fixes.sh update {core}`, then `./fixes.sh save`. "
                "Those that are in upstream disappear by themselves."
            )
        steps.append(
            f"`pins.json`: `core` to `{core}` (now `{pins['core']}`), `rebuild` to 0"
            + (f", `frontend` to `{frontend}+pp1`." if frontend != ours else ".")
        )
    if page_is_new:
        steps.append(
            f"`pins.json`: `landingpage` to `{landingpage}` "
            f"(now `{pins['landingpage']}`)."
        )
    steps += [
        "`NOTICE`: the same versions.",
        "Push to a branch and open a pull request. When the build stops, it names "
        "the text in Home Assistant that changed.",
        "After the merge: push the tag, or start the workflow Build by hand.",
    ]
    lines = [f"{index}. {step}" for index, step in enumerate(steps, 1)]
    return "\n".join(
        [
            f"[Release notes](https://github.com/home-assistant/core/releases/tag/{core})",
            "",
            *lines,
            *(["", f"Our own fixes on {core}:", "```", fixes, "```"] if fixes else []),
        ]
    )


def main() -> None:
    """Look up the versions and print the result."""
    pins = json.loads((ROOT / "pins.json").read_text())
    core = get(VERSIONS)["homeassistant"]["default"]
    manifest = get(f"{CORE}/{core}/homeassistant/components/frontend/manifest.json")
    frontend = manifest["requirements"][0].partition("==")[2]
    landingpage = get(LANDINGPAGE)["tag_name"]
    fixes = check_fixes(core) if core != pins["core"] else ""
    if text := describe(pins, core, frontend, landingpage, fixes):
        print(f"Home Assistant {core} is available")
        print(text)


if __name__ == "__main__":
    sys.exit(main())
