"""Our own fixes reach the image, or the build stops."""

import json
from pathlib import Path
import re
import subprocess

import pytest
import upstream

import fixes


@pytest.fixture
def tree(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return the tree of an image with one integration, and no fixes."""
    hue = tmp_path / "homeassistant/components/hue"
    (hue / "translations").mkdir(parents=True)
    (hue / "light.py").write_text("one\ntwo\n")
    write(tmp_path / "homeassistant/strings.json", {"common": {"on": "On"}})
    write(hue / "strings.json", {"a": "[%key:common::on%]", "b": "Old", "c": "Same"})
    # Home Assistant already improved the text of "c" in the image
    write(hue / "translations/en.json", {"a": "On", "b": "Old", "c": "Better"})
    write(hue / "translations/nl.json", {"a": "Aan", "b": "Oud", "c": "Beter"})
    (tmp_path / "requirements_all.txt").write_text("aiohue==1\n")
    monkeypatch.setattr(fixes, "FIXES", tmp_path / "fixes")
    fixes.FIXES.mkdir()
    return tmp_path


def write(file: Path, data: dict) -> None:
    """Write JSON."""
    file.write_text(json.dumps(data, indent=2) + "\n")


def read(tree: Path, language: str) -> dict:
    """Read a translation."""
    file = tree / f"homeassistant/components/hue/translations/{language}.json"
    return json.loads(file.read_text())


def add_fix(tree: Path, **changes: str | None) -> Path:
    """Write a fix that gives files another content, or removes them."""
    source = tree / "source"

    def git(*command: str) -> str:
        return subprocess.run(
            ["git", *command], capture_output=True, check=True, cwd=source, text=True
        ).stdout

    source.mkdir()
    git("init")
    for file, content in changes.items():
        (source / file).parent.mkdir(parents=True, exist_ok=True)
        if (tree / file).exists():
            (source / file).write_text((tree / file).read_text())
            git("add", file)
            if content is None:
                (source / file).unlink()
        if content is not None:
            (source / file).write_text(content)
    before = git("write-tree").strip()
    git("add", "--all")
    fix = fixes.FIXES / "0001-test.patch"
    fix.write_text(git("diff", "--cached", "--find-renames", "--full-index", before))
    return fix


LIGHT = "homeassistant/components/hue/light.py"
STRINGS = "homeassistant/components/hue/strings.json"


def test_tests_are_left_out(tree: Path) -> None:
    """The image has no tests, the rest is applied."""
    fix = add_fix(tree, **{LIGHT: "one\n2\n", "tests/components/hue/test_x.py": "x\n"})
    assert fixes.apply_fix(tree, fix) == [LIGHT]
    assert (tree / LIGHT).read_text() == "one\n2\n"
    assert not (tree / "tests").exists()


@pytest.mark.parametrize(
    ("file", "message"),
    [
        ("tests/components/hue/test_x.py", "changes nothing in the image"),
        # Replaced by overlay/cloud
        ("homeassistant/components/cloud/const.py", "changes nothing in the image"),
        ("rootfs/etc/x", "changes rootfs/etc/x, which a fix cannot do"),
    ],
)
def test_fix_without_effect(tree: Path, file: str, message: str) -> None:
    """A fix that would do nothing stops the build."""
    with pytest.raises(fixes.FixError, match=message):
        fixes.apply_fix(tree, add_fix(tree, **{file: "x\n"}))


def test_fix_does_not_fit(tree: Path) -> None:
    """The text around the change must be the same."""
    fix = add_fix(tree, **{LIGHT: "one\n2\n"})
    (tree / LIGHT).write_text("1\ntwo\n")
    with pytest.raises(fixes.FixError, match="does not fit"):
        fixes.apply_fix(tree, fix)


def test_fix_in_another_place(tree: Path) -> None:
    """The same lines are there twice, and git takes the wrong ones."""
    lines = "    a\n    b\n    c\n    old\n    d\n    e\n    f\n"
    before = f"def user():\n{lines}def zeroconf():\n"
    (tree / LIGHT).write_text(before + lines)
    fix = add_fix(tree, **{LIGHT: before + lines.replace("old", "new")})
    # A new version has one function more in front
    (tree / LIGHT).write_text(f"def first():\n{lines}{before}{lines}")
    with pytest.raises(fixes.FixError, match="was not made for this version"):
        fixes.apply_fix(tree, fix)
    text = (tree / LIGHT).read_text()
    assert text == f"def first():\n{lines}{before.replace('old', 'new')}{lines}"


def test_fix_from_github(tree: Path) -> None:
    """A patch that somebody downloaded has short ids, they are checked too."""
    fix = add_fix(tree, **{LIGHT: "one\n2\n"})
    text = re.sub(r"(?<=[ .])([0-9a-f]{11})[0-9a-f]{29}", r"\1", fix.read_text())
    assert text != fix.read_text()
    fix.write_text(text)
    before = (tree / LIGHT).read_text()
    assert fixes.apply_fix(tree, fix) == [LIGHT]
    (tree / LIGHT).write_text(before)
    fix.write_text(re.sub(r"\.\.[0-9a-f]+", "..1234567890a", text))
    with pytest.raises(fixes.FixError, match="was not made for this version"):
        fixes.apply_fix(tree, fix)


def test_moved_and_removed_files(tree: Path) -> None:
    """There is nothing to compare in those, and that is no reason to stop."""
    lamp = LIGHT.replace("light", "lamp")
    fix = add_fix(tree, **{LIGHT: None, lamp: "one\ntwo\n", STRINGS: None})
    assert "similarity index 100%" in fix.read_text()
    assert set(fixes.apply_fix(tree, fix)) == {lamp, STRINGS}
    assert (tree / lamp).read_text() == "one\ntwo\n"
    assert not (tree / LIGHT).exists()


def test_changed_text(tree: Path) -> None:
    """Users see the new text, and not a translation of the old one."""
    package = tree / "homeassistant"
    before = fixes.english_texts(package)
    write(package / "strings.json", {"common": {"on": "Switched on"}})
    # The new text of "c" is what the image has already
    texts = {"a": "[%key:common::on%]", "b": "Old", "c": "Better", "d": {"e.f": "New"}}
    write(tree / STRINGS, texts)
    fixes.update_texts(package, before, fixes.english_texts(package))
    assert read(tree, "en") == {
        "a": "Switched on",
        "b": "Old",
        "c": "Better",
        "d": {"e.f": "New"},
    }
    assert read(tree, "nl") == {"b": "Oud", "c": "Beter"}


def test_reference_to_nothing(tree: Path) -> None:
    """A wrong reference would show its code to users."""
    write(tree / STRINGS, {"a": "[%key:common::off%]"})
    with pytest.raises(fixes.FixError, match="common::off"):
        fixes.english_texts(tree / "homeassistant")


def test_changed_by(tree: Path) -> None:
    """An error in a file that we changed ourselves says so."""
    add_fix(tree, **{LIGHT: "one\n", STRINGS: "{}\n"})
    for message in (
        "components/hue/light.py: expected 1x",
        "components/hue/light.py:12: names the cloud service",
        "components/hue/translations/nl.json: a still has the old name",
    ):
        assert fixes.changed_by(message) == "0001-test.patch"
    assert fixes.changed_by("components/hue/sensor.py: expected 1x") is None


HUE = "tests/components/hue"
HELPERS = "homeassistant/helpers"
HUE_AND_DT = ["homeassistant/util/dt.py", f"{HUE}/test_light.py"]


@pytest.fixture
def source(tmp_path: Path) -> Path:
    """Return a source of Home Assistant that has only tests."""
    for file in (
        f"{HUE}/test_light.py",
        "common.py",
        "helpers/template/test_init.py",
        "helpers/test_condition.py",
        "util/test_dt.py",
        "util/yaml/test_init.py",
    ):
        path = tmp_path / "tests" / file.removeprefix("tests/")
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    return tmp_path


@pytest.mark.parametrize(
    ("files", "expected"),
    [
        (["homeassistant/components/hue/light.py"], {HUE}),
        (["homeassistant/util/dt.py"], {"tests/util/test_dt.py"}),
        # The tests that are in the fix, and those of what it changes
        (HUE_AND_DT, {"tests/util/test_dt.py", f"{HUE}/test_light.py"}),
        (["homeassistant/components/hue/light.py", f"{HUE}/test_light.py"], {HUE}),
        (["homeassistant/const.py", f"{HUE}/test_light.py"], {f"{HUE}/test_light.py"}),
        ([f"{HUE}/snapshots/test_light.ambr"], {f"{HUE}/test_light.py"}),
        ([f"{HUE}/fixtures/a.json"], {HUE}),
        # The closest ones
        ([f"{HELPERS}/template/__init__.py"], {"tests/helpers/template/test_init.py"}),
        ([f"{HELPERS}/condition/entity.py"], {"tests/helpers/test_condition.py"}),
        (["homeassistant/util/yaml/loader.py"], {"tests/util/yaml"}),
        ([f"{HELPERS}/trace.py", "tests/common.py"], {"tests/helpers"}),
        # No code
        (["homeassistant/generated/dhcp.py", "requirements_all.txt"], set()),
        (["homeassistant/components/old/manifest.json"], set()),
    ],
)
def test_choice_of_tests(source: Path, files: list[str], expected: set[str]) -> None:
    """The tests in a fix run, and those closest to what it changes."""
    assert upstream.tests_of(files, source) == expected


@pytest.mark.parametrize("file", ["const.py", "components/old/sensor.py"])
def test_code_without_tests(source: Path, file: str) -> None:
    """Nothing would notice a broken fix there."""
    files = [f"homeassistant/{file}", "homeassistant/util/dt.py"]
    with pytest.raises(LookupError, match=f"no tests for homeassistant/{file}, add"):
        upstream.tests_of(files, source)
