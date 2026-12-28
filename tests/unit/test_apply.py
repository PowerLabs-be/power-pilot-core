"""The edits stop when Home Assistant changes the text they need."""

import json
from pathlib import Path

import pytest

import apply
import fixes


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


@pytest.fixture
def overlay(tree: apply.Tree, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict:
    """Return the manifest of an integration of our own."""
    folder = tmp_path / "overlay/ems"
    (folder / "translations").mkdir(parents=True)
    (folder / "translations/en.json").write_text("{}")
    (tree.package / "generated").mkdir()
    flows = tree.package / "generated/config_flows.py"
    flows.write_text(
        'FLOWS = {\n    "helper": [\n    ],\n    "integration": [\n    ],\n}\n'
    )
    names = tree.package / "generated/integrations.json"
    names.write_text('{"integration": {}, "helper": {}, "translated_name": []}')
    monkeypatch.setattr(fixes, "OVERLAYS", [folder])
    return {"domain": "ems", "name": "EMS", "config_flow": True, "codeowners": []}


def offer(tree: apply.Tree, manifest: dict) -> tuple[str, dict]:
    """Write the manifest, return the lists that Core reads."""
    (fixes.OVERLAYS[0] / "manifest.json").write_text(json.dumps(manifest))
    apply.offer_integrations(tree)
    generated = tree.package / "generated"
    flows = (generated / "config_flows.py").read_text()
    return flows, json.loads((generated / "integrations.json").read_text())


@pytest.mark.parametrize("kind", ["helper", "integration"])
def test_own_integration(tree: apply.Tree, overlay: dict, kind: str) -> None:
    """It gets into both lists of Core."""
    if kind == "helper":
        overlay["integration_type"] = "helper"
    flows, integrations = offer(tree, overlay)
    assert f'"{kind}": [\n        "ems",\n    ]' in flows
    assert integrations[kind]["ems"] == {
        "name": "EMS",
        "config_flow": True,
        "integration_type": overlay.get("integration_type", "hub"),
    }


def test_own_integration_without_config_flow(tree: apply.Tree, overlay: dict) -> None:
    """It cannot be added, so it is not in the lists."""
    flows, integrations = offer(tree, overlay | {"config_flow": False})
    assert "ems" not in flows
    assert not integrations["integration"]


def test_own_integration_with_discovery(tree: apply.Tree, overlay: dict) -> None:
    """Core reads that from files that we do not write, so it would not work."""
    with pytest.raises(apply.AnchorError, match="ems: zeroconf has no effect"):
        offer(tree, overlay | {"zeroconf": ["_ems._tcp.local."]})


@pytest.mark.parametrize("language", ["en", "nl"])
def test_own_integration_with_reference(
    tree: apply.Tree, overlay: dict, language: str
) -> None:
    """Only Home Assistant's own build fills in references."""
    file = fixes.OVERLAYS[0] / f"translations/{language}.json"
    file.write_text('{"title": "[%key:common::x%]"}')
    with pytest.raises(apply.AnchorError, match=rf"ems: write out .* {language}\.json"):
        offer(tree, overlay)
