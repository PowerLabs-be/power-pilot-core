#!/usr/bin/env python3
"""Compare pins.json with what Home Assistant and our frontend released.

Prints the text for an issue when there is something newer, nothing otherwise.
The first line is the title.
"""

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any
from urllib.request import Request, urlopen

ROOT = Path(__file__).parent.parent
GITHUB = "https://api.github.com/repos"
VERSIONS = "https://version.home-assistant.io/stable.json"
CORE = "https://raw.githubusercontent.com/home-assistant/core"
LANDINGPAGE = f"{GITHUB}/home-assistant/landingpage/releases/latest"
FRONTEND = f"{GITHUB}/PowerLabs-be/power-pilot-frontend/releases?per_page=100"


def number(version: str) -> tuple[int, ...]:
    """Return a version for comparing."""
    return tuple(int(part) for part in version.split("."))


def get(url: str) -> Any:
    """Download JSON."""
    # The version server refuses the default name of urllib
    headers = {"User-Agent": "version-check"}
    # Without a login GitHub answers a few times per hour, to all users of the
    # computer that runs this
    if url.startswith(f"{GITHUB}/") and (token := os.environ.get("GH_TOKEN")):
        headers["Authorization"] = f"Bearer {token}"
    request = Request(url, headers=headers)
    with urlopen(request, timeout=30) as response:
        return json.load(response)


def check_fixes(core: str) -> str:
    """Return how our own fixes fit on a version, one per line."""
    if not list(ROOT.glob("fixes/*.patch")):
        return ""
    command = [ROOT / "fixes.sh", "check", core]
    result = subprocess.run(command, check=False, stdout=subprocess.PIPE, text=True)
    return result.stdout.strip() or "The check of our fixes failed, see the log"


def newest_build(frontend: str, tags: tuple[str, ...]) -> str:
    """Return our newest build of a frontend version: +pp10 comes after +pp9."""
    builds = [
        int(build)
        for tag in tags
        for version, _, build in [tag.partition("+pp")]
        if version == frontend and build.isdecimal()
    ]
    return f"{frontend}+pp{max(builds)}" if builds else ""


def describe(
    pins: dict,
    core: str,
    frontend: str,
    landingpage: str,
    *,
    fixes: str = "",
    tags: tuple[str, ...] = (),
) -> str:
    """Return the title and the steps to take, or nothing."""
    core_is_new = number(core) > number(pins["core"])
    page_is_new = number(landingpage) > number(pins["landingpage"])
    now = pins["frontend"].partition("+")[0]
    if not core_is_new:
        frontend = now
    # The pin too, so this never goes back when a release was removed
    build = newest_build(frontend, (*tags, pins["frontend"]))
    # A build of another version is a part of the update of Home Assistant
    frontend_is_new = frontend == now and build != pins["frontend"]
    if not (core_is_new or page_is_new or frontend_is_new):
        return ""

    news = []
    steps = []
    if core_is_new:
        news.append(f"Home Assistant {core}")
        if not build:
            build = f"{frontend}+pp1"
            steps.append(
                f"Frontend: publish `{build}`. In power-pilot-frontend, start with "
                f"`brand/upstream.sh update {frontend}`. "
                "[Its first page](https://github.com/PowerLabs-be/power-pilot-frontend) "
                "has all steps."
            )
        if fixes:
            steps.append(
                f"Our own fixes: `./fixes.sh update {core}`, then `./fixes.sh save`. "
                "`moved` is normal, `in upstream` disappears by itself. Solve a "
                "`conflict` in `work/`, `git status` says how."
            )
        steps.append(
            f"`pins.json`: `core` to `{core}` (now `{pins['core']}`), `rebuild` to 0."
        )
    else:
        steps.append(
            f"`pins.json`: `rebuild` to {pins['rebuild'] + 1}, because Home Assistant "
            f"stays `{pins['core']}`."
        )
    if build != pins["frontend"]:
        steps.append(
            f"`pins.json`: `frontend` to `{build}` (now `{pins['frontend']}`)."
        )
    if frontend_is_new:
        news.append(f"our frontend {build}")
    if page_is_new:
        news.append(f"landing page {landingpage}")
        steps.append(
            f"`pins.json`: `landingpage` to `{landingpage}` "
            f"(now `{pins['landingpage']}`)."
        )
    if core_is_new or page_is_new:
        steps.append("`NOTICE`: the same versions.")
    steps += [
        "Push to a branch and open a pull request. When the build stops, it names "
        "the text in Home Assistant that changed.",
        "After the merge: Actions > Build > Run workflow. That publishes.",
        "Devices get it when you release it in "
        "[power-pilot-version](https://github.com/PowerLabs-be/power-pilot-version): "
        "Actions > Release or update, part `core`. First `beta`, a day later `stable`.",
    ]
    lines = [f"New: {', '.join(news)}"]
    if core_is_new:
        page = f"https://github.com/home-assistant/core/releases/tag/{core}"
        lines += [f"[Release notes]({page})", ""]
    lines += [f"{index}. {step}" for index, step in enumerate(steps, 1)]
    if core_is_new and fixes:
        lines += ["", f"Our own fixes on {core}:", "```", fixes, "```"]
    return "\n".join(lines)


def main() -> None:
    """Look up the versions and print the result."""
    pins = json.loads((ROOT / "pins.json").read_text())
    core = get(VERSIONS)["homeassistant"]["default"]
    manifest = get(f"{CORE}/{core}/homeassistant/components/frontend/manifest.json")
    frontend = manifest["requirements"][0].partition("==")[2]
    landingpage = get(LANDINGPAGE)["tag_name"]
    tags = tuple(release["tag_name"] for release in get(FRONTEND))
    fixes = check_fixes(core) if core != pins["core"] else ""
    if text := describe(pins, core, frontend, landingpage, fixes=fixes, tags=tags):
        print(text)


if __name__ == "__main__":
    sys.exit(main())
