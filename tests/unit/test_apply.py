"""The edits stop when Home Assistant changes the text they need."""

from pathlib import Path

import pytest

import apply


@pytest.fixture
def tree(tmp_path: Path) -> apply.Tree:
    """Return a tree with one file."""
    (tmp_path / "homeassistant").mkdir()
    (tmp_path / "homeassistant/x.py").write_text("one\ntwo\ntwo\n")
    return apply.Tree(tmp_path)


def content(tree: apply.Tree) -> str:
    """Return the text of that file."""
    return (tree.package / "x.py").read_text()


def test_sub(tree: apply.Tree) -> None:
    """The number of matches must be exact."""
    tree.sub("x.py", "one", "1")
    tree.sub("x.py", "two", "2", 2)
    assert content(tree) == "1\n2\n2\n"


@pytest.mark.parametrize(("old", "count"), [("three", 1), ("two", 1), ("one", 2)])
def test_changed_anchor(tree: apply.Tree, old: str, count: int) -> None:
    """Nothing is written when an anchor is gone or not unique."""
    with pytest.raises(apply.AnchorError, match=r"x\.py: expected"):
        tree.sub("x.py", old, "new", count)
    assert content(tree) == "one\ntwo\ntwo\n"


def test_drop_keys(tree: apply.Tree) -> None:
    """Only the named keys go."""
    text = 'T = {\n    "a": {\n        "x": 1,\n    },\n    "b": {},\n    "c": {},\n}\n'
    (tree.package / "x.py").write_text(text)
    tree.drop_keys("x.py", "a", "c")
    assert content(tree) == 'T = {\n    "b": {},\n}\n'
    with pytest.raises(apply.AnchorError, match="no key a"):
        tree.drop_keys("x.py", "a")


@pytest.mark.parametrize(
    ("version", "patch"), [("2026.12.3", "3"), ("2026.12.3.1", "3.1")]
)
def test_version(tree: apply.Tree, version: str, patch: str) -> None:
    """A rebuild shows its number."""
    text = 'MAJOR_VERSION: Final = 2026\nMINOR_VERSION: Final = 12\nPATCH_VERSION: Final = "{}"\n'
    (tree.package / "const.py").write_text(text.format("3"))
    apply.set_version(tree, "2026.12.3", version)
    assert (tree.package / "const.py").read_text() == text.format(patch)


@pytest.mark.parametrize("version", ["2026.12.4", "2026.12.30", ""])
def test_version_of_another_core(tree: apply.Tree, version: str) -> None:
    """The version must belong to the pinned Core."""
    with pytest.raises(apply.AnchorError, match="does not belong"):
        apply.set_version(tree, "2026.12.3", version)
