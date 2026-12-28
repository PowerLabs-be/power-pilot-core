#!/usr/bin/env python3
"""Read pins.json for the build script and the workflows.

pins.py version             tag and label of the Core image, e.g. 2026.12.4
pins.py frontend            a value from pins.json
pins.py arch <machine>      amd64 or arm64
pins.py matrix              the machines, as a GitHub Actions matrix
"""

import json
from pathlib import Path
import sys

PINS = json.loads((Path(__file__).parent / "pins.json").read_text())
RUNNERS = {"amd64": "ubuntu-24.04", "arm64": "ubuntu-24.04-arm"}


def version() -> str:
    """Return the version: the number of Home Assistant, rebuilds add .1, .2 ..."""
    return PINS["core"] + (f".{PINS['rebuild']}" if PINS["rebuild"] else "")


def matrix() -> dict:
    """Return every machine with the runner that builds it without emulation."""
    return {
        "include": [
            {"machine": machine, "runner": RUNNERS[arch]}
            for machine, arch in PINS["machines"].items()
        ]
    }


def main(what: str, *args: str) -> None:
    """Print one value."""
    if what == "version":
        print(version())
    elif what == "matrix":
        print(json.dumps(matrix()))
    elif what == "arch":
        print(PINS["machines"][args[0]])
    else:
        print(PINS[what])


if __name__ == "__main__":
    main(*sys.argv[1:])
