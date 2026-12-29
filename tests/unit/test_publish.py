"""A published version is never replaced, whatever the registry answers."""

import json
import os
from pathlib import Path
import subprocess

import pytest

SCRIPT = Path(__file__).parent.parent.parent / "ci/publish.sh"
# Stands in for skopeo and cosign. ANSWER is what the registry says about a tag.
TOOL = """#!/usr/bin/env bash
case "$*" in
  *login*) cat >/dev/null ;;
  *--config*landingpage*) echo "${LABELS/VERSION/landingpage}" ;;
  *--config*) echo "${LABELS/VERSION/1.0}" ;;
  *--raw*docker://*)
    [[ "$ANSWER" == sha256:* ]] && echo "$ANSWER" && exit
    echo "$ANSWER" >&2
    exit 1
    ;;
  *--raw*) echo sha256:new ;;
  manifest-digest*) cat "$2" ;;
  # Without --raw it wants an image for the processor of this computer
  inspect*) echo "no image found in image index for architecture amd64" >&2; exit 1 ;;
  copy*) echo "${*: -1}" >>"$PUSHED" ;;
esac
"""
IMAGE = "docker://ghcr.io/powerlabs-be/green-power-pilot-core"
BASH = "echo ${BASH_VERSINFO[0]}"


@pytest.mark.skipif(
    int(subprocess.check_output(["bash", "-c", BASH])) < 4,
    reason="the script runs on GitHub, the bash of macOS is too old for it",
)
@pytest.mark.parametrize(
    ("answer", "pushed", "message"),
    [
        ("reading manifest 1.0 in x: manifest unknown", ["1.0", "landingpage"], ""),
        ("sha256:new", [], ""),
        ("sha256:old", [], "exists with other content"),
        ("received unexpected HTTP status: 503", [], "Can't see if"),
        ("reading manifest 1.0 in x: denied", [], "Can't see if"),
    ],
)
def test_publish(tmp_path: Path, answer: str, pushed: list[str], message: str) -> None:
    """Only a clear "not there" is a reason to push."""
    for name in ("skopeo", "cosign"):
        (tmp_path / name).write_text(TOOL)
        (tmp_path / name).chmod(0o755)
    labels = {"io.hass.version": "VERSION", "io.hass.machine": "green"}
    (tmp_path / "pushed").touch()
    result = subprocess.run(
        [SCRIPT, "green", "1.0", "images"],
        capture_output=True,
        check=False,
        env={
            "ANSWER": answer,
            "GH_TOKEN": "x",
            "GITHUB_ACTOR": "x",
            "GITHUB_REPOSITORY_OWNER": "PowerLabs-be",
            "GITHUB_STEP_SUMMARY": str(tmp_path / "summary"),
            "LABELS": json.dumps({"config": {"Labels": labels}}),
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "PUSHED": str(tmp_path / "pushed"),
        },
        text=True,
    )
    assert (tmp_path / "pushed").read_text().split() == [f"{IMAGE}:{t}" for t in pushed]
    assert message in result.stdout
    assert bool(result.returncode) is bool(message), result.stderr
