"""Agreements between the files of this repository."""

import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.request import Request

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


NOW = {
    "core": "2026.12.3",
    "rebuild": 0,
    "frontend": "1.0+pp9",
    "landingpage": "2026.10.0",
}


@pytest.mark.parametrize(
    ("core", "frontend", "page", "tags", "title", "steps"),
    [
        (
            *("2026.12.10", "1.0", "2026.10.0", ["1.0+pp9"]),
            "New: Home Assistant 2026.12.10",
            ("`core` to `2026.12.10` (now `2026.12.3`), `rebuild` to 0", "`NOTICE`"),
        ),
        (
            *("2027.1.0", "2.0", "2026.10.0", ["1.0+pp10"]),
            "New: Home Assistant 2027.1.0",
            ("`brand/upstream.sh update 2.0`", "`frontend` to `2.0+pp1`"),
        ),
        # We did the first step, that is no news
        (
            *("2027.1.0", "2.0", "2026.10.0", ["2.0+pp1", "2.0+pp2"]),
            "New: Home Assistant 2027.1.0",
            ("`frontend` to `2.0+pp2` (now `1.0+pp9`)",),
        ),
        (
            *("2026.12.3", "1.0", "2027.1.0", []),
            "New: landing page 2027.1.0",
            ("`landingpage` to `2027.1.0`", "`rebuild` to 1", "`NOTICE`"),
        ),
        (
            *("2026.12.3", "1.0", "2026.10.0", ["1.0+pp10", "1.0+pp9", "1.0", "1.0+x"]),
            "New: our frontend 1.0+pp10",
            ("`frontend` to `1.0+pp10`", "`rebuild` to 1"),
        ),
    ],
)
def test_upstream(core, frontend, page, tags, title, steps) -> None:
    """An issue has a title of its own, and all steps up to the devices."""
    text = check_upstream.describe(NOW, core, frontend, page, tags=tags)
    first, *lines = text.splitlines()
    assert first == title
    assert all(any(step in line for line in lines) for step in steps), text
    numbers = [line.partition(".")[0] for line in lines if line[:1].isdigit()]
    assert numbers == [str(index + 1) for index in range(len(numbers))]
    assert "Actions > Release or update, part `core`" in lines[-1]
    assert ("upstream.sh" in text) is ("2.0+pp1" in text)
    assert ("`NOTICE`" in text) is ("our frontend" not in text)


@pytest.mark.parametrize("core", ["2026.12.3", "2026.12.2"])
def test_nothing_new(core: str) -> None:
    """Something older is not a reason for an issue."""
    tags = ["1.0+pp8", "20260424.2", "2.0+pp1"]
    assert not check_upstream.describe(NOW, core, "0.9", "2026.9.0", tags=tags)


def test_upstream_with_fixes() -> None:
    """The issue says which of our own fixes need work."""
    fixes = "moved:       0001-x\nconflict:    0002-y"
    text = check_upstream.describe(NOW, "2027.1.0", "1.0", "2026.10.0", fixes=fixes)
    assert "`./fixes.sh update 2027.1.0`, then `./fixes.sh save`" in text
    assert f"```\n{fixes}\n```" in text


@pytest.mark.parametrize(
    ("url", "header"),
    [
        (check_upstream.LANDINGPAGE, "Bearer x"),
        (check_upstream.FRONTEND, "Bearer x"),
        # The token is for GitHub only
        (check_upstream.VERSIONS, None),
        (check_upstream.CORE, None),
        ("https://api.github.com.example.com/repos/x", None),
    ],
)
def test_login(monkeypatch: pytest.MonkeyPatch, url: str, header: str | None) -> None:
    """Without it, GitHub refuses when others use the same address a lot."""
    asked = []

    def answer(request: Request, timeout: int) -> io.BytesIO:
        asked.append(request)
        return io.BytesIO(b"{}")

    monkeypatch.setenv("GH_TOKEN", "x")
    monkeypatch.setattr(check_upstream, "urlopen", answer)
    assert check_upstream.get(url) == {}
    assert asked[0].get_header("Authorization") == header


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
    # A tag of Home Assistant says nothing about us
    run("git", "push", "origin", f"HEAD:refs/tags/{version}")
    assert "not published yet" in commit().stdout
    run("git", "push", "origin", f"HEAD:refs/tags/pp-{version}")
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
