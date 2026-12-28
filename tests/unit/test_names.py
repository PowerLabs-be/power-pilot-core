"""The name rule and the transform of texts."""

import json
from pathlib import Path

import pytest

import names

rule = names.rule


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Restart Home Assistant.", "Restart Power Pilot."),
        # Endings and other separators
        ("Je Home Assistant-instantie", "Je Power Pilot-instantie"),
        ("Deine Home-Assistant-Instanz", "Deine Power-Pilot-Instanz"),
        ("Home\u00a0Assistant", "Power\u00a0Pilot"),
        ("w Home Assistancie", "w Power Pilotie"),
        ("Home Assistnt に", "Power Pilot に"),
        ("Home Assistant OS, Home Assistant Core", "Power Pilot OS, Power Pilot Core"),
        ("a Home Assistant Bluetooth adapter", "a Power Pilot Bluetooth adapter"),
        # French, also with a typographic apostrophe
        ("Les journaux d'Home Assistant", "Les journaux de Power Pilot"),
        ("D\u2019Home Assistant", "De Power Pilot"),
        ("Le hub d'Home Assistant Green", "Le hub d'Home Assistant Green"),
        ("'Home Assistant'", "'Power Pilot'"),
        # Real names
        ("Home Assistant Green", "Home Assistant Green"),
        ("Home Assistant Greenのエントリ", "Home Assistant Greenのエントリ"),
        ("Home Assistant Connect ZBT-2", "Home Assistant Connect ZBT-2"),
        ("the Home Assistant Companion app", "the Home Assistant Companion app"),
        ("Is My Home Assistant set up?", "Is My Home Assistant set up?"),
        (
            "Home Assistant: https://example.com/Home-Assistant",
            "Power Pilot: https://example.com/Home-Assistant",
        ),
        # Not a product name
        ("homeassistant.restart", "homeassistant.restart"),
        ("homeassistant://config", "homeassistant://config"),
        ("assistance at home", "assistance at home"),
    ],
)
def test_brand(text: str, expected: str) -> None:
    """Names change, real names and identifiers stay. Twice is the same as once."""
    assert rule.brand(text) == expected
    assert rule.brand(expected) == expected


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Home Assistant Cloud", True),
        ("Home Assistant Cloudに接続", True),
        ("Power Pilot Link", True),
        ("Nabu Casa", True),
        ("Okay Nabu", False),
        ("Home Assistant", False),
        ("get My Home Assistant link", False),
        ("Naburige netwerken", False),
    ],
)
def test_names_cloud_service(text: str, expected: bool) -> None:
    """The cloud service is recognized under both names."""
    assert rule.names_cloud_service(text) is expected


def test_brand_external() -> None:
    """A text of someone else never gets a cloud service of ours."""
    assert (
        rule.brand_external("Home Assistant Cloud by Nabu Casa needs Home Assistant 1")
        == "cloud service by cloud service needs Power Pilot 1"
    )


@pytest.fixture
def package(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Return a tree with one integration."""
    monkeypatch.setattr(names, "OWN_TEXTS", {})
    monkeypatch.setattr(names, "KEEP_KEYS", {})
    (tmp_path / "components/hue/translations").mkdir(parents=True)
    return tmp_path


def write(package: Path, **languages: dict) -> None:
    """Write translations."""
    for language, data in languages.items():
        (package / f"components/hue/translations/{language}.json").write_text(
            json.dumps(data)
        )


def read(package: Path, language: str) -> dict:
    """Read a translation."""
    file = package / f"components/hue/translations/{language}.json"
    return json.loads(file.read_text())


def test_translation_follows_english(package: Path) -> None:
    """A real name stays, also when the word order hides it."""
    write(
        package,
        en={"a": "The Home Assistant Companion app", "b": "Restart Home Assistant"},
        fr={"a": "L'application Home Assistant", "b": "Redémarrer Home Assistant"},
    )
    names.rename_translations(package)
    assert read(package, "fr") == {
        "a": "L'application Home Assistant",
        "b": "Redémarrer Power Pilot",
    }


def test_new_cloud_text_stops_the_build(package: Path) -> None:
    """A person must decide what to do with it."""
    write(package, en={"config": {"abort": {"x": "Log in to Home Assistant Link"}}})
    with pytest.raises(
        names.NameRuleError, match=r"components/hue/.*: config\.abort\.x"
    ):
        names.rename_translations(package)


def test_own_text(package: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Our text replaces it, other languages fall back to English."""
    monkeypatch.setattr(
        names, "OWN_TEXTS", {("hue", "a.b"): {"en": "Own", "nl": "Eigen"}}
    )
    text = {"a": {"b": "Home Assistant Cloud"}, "c": "x"}
    write(package, en=text, nl=text, es=text)
    names.rename_translations(package)
    assert read(package, "en") == {"a": {"b": "Own"}, "c": "x"}
    assert read(package, "nl") == {"a": {"b": "Eigen"}, "c": "x"}
    assert read(package, "es") == {"c": "x"}


def test_own_text_for_a_fix(package: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A text of a fix is new in every language, we add our own."""
    monkeypatch.setattr(names, "OWN_TEXTS", {("hue", "a.b"): {"nl": "Nieuw"}})
    write(package, en={"a": {"b": "New Home Assistant"}}, de={"a": {"b": "Alt"}})
    names.rename_translations(package)
    assert read(package, "en") == {"a": {"b": "New Power Pilot"}}
    assert read(package, "nl") == {"a": {"b": "Nieuw"}}
    assert read(package, "de") == {}


@pytest.mark.parametrize("table", ["OWN_TEXTS", "KEEP_KEYS"])
def test_unused_key_stops_the_build(
    package: Path, monkeypatch: pytest.MonkeyPatch, table: str
) -> None:
    """A key that was renamed upstream is noticed."""
    write(package, en={"a": "x"})
    value = {("hue", "gone"): {}} if table == "OWN_TEXTS" else {"hue": ("gone",)}
    monkeypatch.setattr(names, table, value)
    with pytest.raises(names.NameRuleError, match="no longer exists"):
        names.rename_translations(package)


def test_python_strings() -> None:
    """Strings change, docstrings, comments, logs and identifiers do not."""
    source = '''"""Home Assistant module."""
import logging
_LOGGER = logging.getLogger(__name__)
# Home Assistant
def é(err):
    """Home Assistant function."""
    _LOGGER.error("Home Assistant %s", err)
    raise HomeAssistantError(f"é {err} Home Assistant {err!r}", "Home Assistant")
'''
    result, count = names.rename_python_strings(source)
    assert count == 2
    assert result == source.replace(
        'f"é {err} Home Assistant {err!r}", "Home Assistant"',
        'f"é {err} Power Pilot {err!r}", "Power Pilot"',
    )


def test_python_name_over_two_lines() -> None:
    """The name can be split, that needs an edit by hand."""
    with pytest.raises(names.NameRuleError, match="two lines"):
        names.rename_python_strings('X = (\n    "Enable Home"\n    " Assistant"\n)\n')
