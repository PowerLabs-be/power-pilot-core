"""The gate finds what the transform does not know."""

import json
from pathlib import Path

import pytest

import gate


@pytest.fixture
def package(tmp_path: Path) -> Path:
    """Return an empty tree."""
    (tmp_path / "components/hue/translations").mkdir(parents=True)
    return tmp_path


@pytest.mark.parametrize(
    "source",
    [
        'X = "Enable Home Assistant Cloud"',
        'X = ("Enable Home"\n " Assistant Cloud")',
        'X = f"Enable Home Assistant {1} Nabu Casa"',
        'X = "https://account.nabucasa.com"',
        'LOGGER.warning("Power Pilot Link is down")',
    ],
)
def test_python_finding(package: Path, source: str) -> None:
    """Every string counts, however it is written."""
    (package / "components/hue/light.py").write_text(source)
    (finding,) = gate.check_python(package)
    assert finding.startswith("components/hue/light.py:")


@pytest.mark.parametrize(
    ("file", "source"),
    [
        ("components/hue/light.py", '"""Home Assistant Cloud."""\n# Nabu Casa\n'),
        ("components/hue/light.py", 'X = "Home Assistant"'),
        ("components/homeassistant_yellow/const.py", 'MANUFACTURER = "Nabu Casa"'),
        (
            "components/power_pilot/const.py",
            'URL = "https://account-link.nabucasa.com"',
        ),
    ],
)
def test_python_allowed(package: Path, file: str, source: str) -> None:
    """Comments, hardware and the one server we still need are fine."""
    (package / file).parent.mkdir(exist_ok=True)
    (package / file).write_text(source)
    assert list(gate.check_python(package)) == []


def test_translations(package: Path) -> None:
    """All languages are read, not only English."""
    folder = package / "components/hue/translations"
    (folder / "en.json").write_text(json.dumps({"a": "x", "b": "y"}))
    (folder / "tr.json").write_text(
        json.dumps({"a": "Power Pilot Cloud", "b": "Home Assistant"})
    )
    findings = list(gate.check_translations(package))
    assert [f.partition(": ")[2] for f in findings[:2]] == [
        "a names the cloud service",
        "b still has the old name: 'Home Assistant'",
    ]
    assert "base image is not complete" in findings[2]


@pytest.mark.parametrize(
    ("language", "text", "wrong"),
    [
        ("fr", "Lorsqu'Power Pilot démarre", True),
        ("fr", "La version de Power Pilot", False),
        ("it", "La versione de Power Pilot", True),
        ("it", "La versione di Power Pilot", False),
    ],
)
def test_word_before_the_name(
    package: Path, language: str, text: str, wrong: bool
) -> None:
    """A short word in front of the name can be wrong after the change."""
    folder = package / "components/hue/translations"
    (folder / "en.json").write_text('{"a": "Power Pilot"}')
    (folder / f"{language}.json").write_text(json.dumps({"a": text}))
    findings = "\n".join(gate.check_translations(package))
    assert ("a has a wrong word before the name" in findings) is wrong


def test_other_files(package: Path) -> None:
    """Manifests and services are read too, sources of translations are not."""
    (package / "components/hue/manifest.json").write_text('{"name": "Nabu Casa"}')
    (package / "components/hue/strings.json").write_text('{"name": "Nabu Casa"}')
    assert list(gate.check_other_files(package)) == [
        "components/hue/manifest.json: names the cloud service"
    ]


def test_shim(package: Path) -> None:
    """A function that is new upstream must be added to the shim."""
    shim = Path(__file__).parent.parent.parent / "overlay/cloud/__init__.py"
    (package / "components/cloud").mkdir()
    (package / "components/cloud/__init__.py").write_text(shim.read_text())
    (package / "components/hue/__init__.py").write_text(
        "from homeassistant.components import cloud, webhook\n"
        "cloud.async_is_logged_in(hass)\ncloud.async_new(hass)\n"
    )
    (package / "components/hue/light.py").write_text(
        "from homeassistant.components.cloud.const import DATA_CLOUD\n"
    )
    findings = list(gate.check_shim(package))
    assert (
        findings[0] == "components/hue/__init__.py: uses async_new, add it to the shim"
    )
    assert "which the shim does not have" in findings[1]


@pytest.mark.parametrize(
    ("ours", "ok"), [("1.2+pp1", True), ("1.2", False), ("1.3+pp1", False)]
)
def test_frontend_pin(package: Path, ours: str, ok: bool) -> None:
    """Core only runs with the frontend it was made for."""
    (package / "components/frontend").mkdir()
    (package / "components/frontend/manifest.json").write_text(
        '{"requirements": ["home-assistant-frontend==1.2"]}'
    )
    findings = list(gate.check_pin(package, {"core": "1", "frontend": ours}))
    assert (not findings) is ok
