"""Agreements between the files of this repository."""

import json
import os
from pathlib import Path
import re
import shutil
import subprocess

import pytest

import check_upstream
import pins

ROOT = Path(__file__).parent.parent.parent
WORKFLOWS = sorted((ROOT / ".github/workflows").glob("*.yml"))


def test_version(monkeypatch: pytest.MonkeyPatch) -> None:
    """The first build has the number of Home Assistant, a rebuild adds one."""
    monkeypatch.setitem(pins.PINS, "core", "2026.12.3")
    monkeypatch.setitem(pins.PINS, "rebuild", 0)
    assert pins.version() == "2026.12.3"
    monkeypatch.setitem(pins.PINS, "rebuild", 2)
    assert pins.version() == "2026.12.3.2"


def test_matrix() -> None:
    """Every machine is built on its own kind of processor."""
    runners = {row["machine"]: row["runner"] for row in pins.matrix()["include"]}
    assert runners["generic-x86-64"] == "ubuntu-24.04"
    assert runners["raspberrypi5-64"] == "ubuntu-24.04-arm"
    assert set(runners) == set(pins.PINS["machines"])


def test_notice_names_the_versions() -> None:
    """The license asks to say what this is based on."""
    notice = (ROOT / "NOTICE").read_text()
    assert f"Home Assistant Core {pins.PINS['core']} " in notice
    assert f"landing page {pins.PINS['landingpage']}," in " ".join(notice.split())


def test_translations_are_complete() -> None:
    """All our languages have the same keys and placeholders."""

    def shape(node: object, path: str = "") -> dict:
        if isinstance(node, dict):
            return {
                key: value
                for name, child in node.items()
                for key, value in shape(child, f"{path}.{name}").items()
            }
        return {path: sorted(re.findall(r"\{\w+\}|\]\([^)]+\)", node))}

    files = sorted((ROOT / "overlay/power_pilot/translations").glob("*.json"))
    assert [file.stem for file in files] == ["de", "en", "fr", "nl"]
    shapes = [shape(json.loads(file.read_text())) for file in files]
    assert all(other == shapes[0] for other in shapes)


@pytest.mark.parametrize("file", WORKFLOWS, ids=lambda file: file.name)
def test_workflow(file: Path) -> None:
    """Actions have a commit hash, scripts have no expressions, nothing is default."""
    text = file.read_text()
    for action in re.findall(r"uses: (\S+)", text):
        assert re.fullmatch(r"[\w./-]+@[0-9a-f]{40}", action), action
    assert re.search(r"^permissions:\n  contents: read$", text, re.MULTILINE)
    assert "    shell: bash\n" in text
    for script in re.findall(r"^( +)run: \|\n((?:\1  .*\n|\n)+)", text, re.MULTILINE):
        assert "${{" not in script[1], script[1]
    assert not re.search(r"run: [^|\n]*\$\{\{", text)
    assert "secrets." not in text


@pytest.mark.parametrize(
    ("core", "frontend", "page", "expected"),
    [
        ("2026.12.3", "1.0", "2026.10.0", ()),
        ("2026.12.2", "1.0", "2026.10.0", ()),
        ("2026.12.10", "1.0", "2026.10.0", ("`core` to `2026.12.10`",)),
        ("2027.1.0", "2.0", "2026.10.0", ("publish `2.0+pp1`", "`core` to `2027.1.0`")),
        ("2026.12.3", "1.0", "2027.1.0", ("`landingpage` to `2027.1.0`",)),
    ],
)
def test_upstream(core: str, frontend: str, page: str, expected: tuple) -> None:
    """Only something newer gives an issue, with the right steps."""
    now = {"core": "2026.12.3", "frontend": "1.0+pp1", "landingpage": "2026.10.0"}
    text = check_upstream.describe(now, core, frontend, page)
    assert bool(text) is bool(expected)
    assert all(step in text for step in expected)


def test_upstream_with_fixes() -> None:
    """The issue says which of our own fixes need work."""
    now = {"core": "1.0.0", "frontend": "1.0+pp1", "landingpage": "1.0.0"}
    text = check_upstream.describe(now, "1.1.0", "1.0", "1.0.0", "conflict: 0001-x")
    assert "`./fixes.sh update 1.1.0`" in text
    assert "```\nconflict: 0001-x\n```" in text


def test_forgotten_rebuild(tmp_path: Path) -> None:
    """A published version never changes, a fix needs a new number."""
    here = tmp_path / "here"
    for file in ("ci/check_rebuild.sh", "pins.py", "pins.json"):
        (here / file).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(ROOT / file, here / file)
    git = {**os.environ, "GIT_CONFIG_COUNT": "2"}
    for index, key in enumerate(("user.name", "user.email")):
        git |= {f"GIT_CONFIG_KEY_{index}": key, f"GIT_CONFIG_VALUE_{index}": "x"}

    def run(*command: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            command, capture_output=True, check=False, cwd=here, env=git, text=True
        )

    def commit() -> subprocess.CompletedProcess:
        run("git", "add", ".")
        run("git", "commit", "-m", "x")
        return run("ci/check_rebuild.sh")

    run("git", "init")
    run("git", "init", "--bare", "../origin")
    run("git", "remote", "add", "origin", "../origin")
    assert "not published yet" in commit().stdout

    version = run("python3", "pins.py", "version").stdout.strip()
    run("git", "push", "origin", f"HEAD:refs/tags/{version}")
    (here / "README.md").write_text("x")
    assert commit().returncode == 0

    (here / "fixes").mkdir()
    (here / "fixes/0001-x.patch").write_text("x")
    result = commit()
    assert result.returncode == 1
    assert 'Raise "rebuild" in pins.json' in result.stdout

    data = json.loads((here / "pins.json").read_text())
    (here / "pins.json").write_text(json.dumps(data | {"rebuild": 99}))
    assert "not published yet" in commit().stdout
    # A tag of Home Assistant says nothing about us
    assert "not published yet" in commit().stdout
    run("git", "push", "origin", f"HEAD:refs/tags/pp-{version}")
