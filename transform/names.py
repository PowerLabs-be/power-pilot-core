"""Apply the name rule to texts: translations, manifests and Python strings."""

import ast
from collections.abc import Iterator
import importlib.util
import json
from pathlib import Path
import re
from types import ModuleType
from typing import Any

OVERLAY = Path(__file__).parent.parent / "overlay"


def _load_rule() -> ModuleType:
    """Load the rule the integration also uses at runtime."""
    spec = importlib.util.spec_from_file_location(
        "name_rule", OVERLAY / "power_pilot/name_rule.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rule = _load_rule()

# Integrations that are about Home Assistant itself, and our own
SKIP_COMPONENTS = {"analytics_insights", "power_pilot", "version"}

# Texts that point at a name on another device, app or website. Those keep
# showing "Home Assistant", because the names we send out do not change.
# The key is a prefix: "config.step.link" covers everything below it.
KEEP_KEYS = {
    # A page and a token on the website of Axle
    "axle_energy": (
        "config.step.reauth_confirm",
        "config.step.reconfigure",
        "config.step.user",
    ),
    # The client list on the TV
    "braviatv": ("config.step.pin.description",),
    # A switch in the web interface of the device
    "grandstream_home": (
        "config.error.ha_control_disabled",
        "exceptions.ha_control_disabled",
    ),
    # The help pages on home-assistant.io
    "hassio": ("issues.issue_addon_deprecated_addon.fix_flow",),
    # The access request in OctoPrint
    "octoprint": ("config.progress.get_api_key",),
    # The app folder in OneDrive
    "onedrive": (
        "services.delete.fields.destination_path",
        "services.upload.fields.destination_folder",
    ),
    # The device list in the PS4 Second Screen app
    "ps4": ("config.step.creds",),
    # The Extensions tab in Roon
    "roon": ("config.step.link",),
    # The device manager on the TV
    "samsungtv": ("config.abort.auth_missing", "config.error.auth_missing"),
}

_ONLINE_SERVICE = {
    "de": "Diese Integration verwendet einen Onlinedienst, der nicht zu Power Pilot "
    "gehört. Sie kann deshalb nicht eingerichtet oder neu angemeldet werden.",
    "en": "This integration uses an online service that is not part of Power Pilot, "
    "so it cannot be set up or signed in again.",
    "fr": "Cette intégration utilise un service en ligne qui ne fait pas partie de "
    "Power Pilot. Il n'est donc pas possible de la configurer ni de s'y reconnecter.",
    "nl": "Deze integratie gebruikt een onlinedienst die geen deel uitmaakt van Power "
    "Pilot. Je kunt ze daarom niet instellen en je er niet opnieuw bij aanmelden.",
}
# Our own texts, by integration and key. Languages that are not listed show
# English. Leave out "en" to keep the English text of Home Assistant or of a fix.
OWN_TEXTS = {
    ("abrp", "config.abort.cloud_not_enabled"): _ONLINE_SERVICE,
    ("aladdin_connect", "config.abort.cloud_not_enabled"): _ONLINE_SERVICE,
    ("homeassistant", "config.abort.cloud_not_connected"): _ONLINE_SERVICE,
}

# Python files with texts that users see, and how many strings change in each.
# Not here: names we send to other devices and services, identifiers, and names
# that the frontend compares (installation types, "Home Assistant starting").
PYTHON_FILES = {
    "auth/mfa_modules/notify.py": 1,
    "auth/mfa_modules/totp.py": 1,
    "auth/providers/homeassistant.py": 1,
    "components/assist_pipeline/pipeline.py": 1,
    "components/backup/entity.py": 2,
    "components/backup/manager.py": 2,
    "components/frontend/helpers.py": 2,
    "components/hassio/backup.py": 3,
    "components/hassio/const.py": 6,
    "components/hassio/coordinator.py": 9,
    "components/hassio/repairs.py": 1,
    "components/hassio/update.py": 3,
    "components/hassio/update_helper.py": 2,
    "components/homeassistant/logbook.py": 1,
    "components/http/auth.py": 1,
    "components/llm/__init__.py": 1,
    "components/notify/__init__.py": 1,
    "components/recorder/migration.py": 1,
    "components/recovery_mode/__init__.py": 1,
    "components/telegram_bot/config_flow.py": 1,
    "helpers/llm.py": 2,
}

_LOG_METHODS = {
    "critical",
    "debug",
    "error",
    "exception",
    "info",
    "log",
    "warning",
}


class NameRuleError(Exception):
    """A text needs a decision by a person."""


def flatten(node: Any, path: tuple[str, ...] = ()) -> Iterator[tuple[tuple, str]]:
    """Yield all texts of a translation file with the path to them."""
    if isinstance(node, dict):
        for key, value in node.items():
            yield from flatten(value, (*path, key))
    elif isinstance(node, str):
        yield path, node


def nest(texts: dict[tuple[str, ...], str]) -> dict:
    """Turn the result of flatten back into a translation file."""
    result: dict = {}
    for (*path, name), text in texts.items():
        node = result
        for part in path:
            node = node.setdefault(part, {})
        node[name] = text
    return result


def walk(node: Any) -> Iterator[tuple[str, str]]:
    """Yield all texts of a translation file with their key."""
    for path, text in flatten(node):
        yield ".".join(path), text


def is_kept_key(component: str, key: str) -> bool:
    """Return if a text must keep the original name."""
    return any(
        key == prefix or key.startswith(f"{prefix}.")
        for prefix in KEEP_KEYS.get(component, ())
    )


def rename_translations(package: Path) -> str:
    """Rename all languages of all integrations."""
    changed = files = 0
    unused_texts = set(OWN_TEXTS)
    unused_prefixes = {
        (component, prefix) for component, keys in KEEP_KEYS.items() for prefix in keys
    }

    for folder in sorted((package / "components").glob("*/translations")):
        component = folder.parent.name
        if component in SKIP_COMPONENTS:
            continue
        own = {
            key: texts for (name, key), texts in OWN_TEXTS.items() if name == component
        }
        english = dict(walk(json.loads((folder / "en.json").read_text("utf-8"))))
        for key, text in english.items():
            if rule.names_cloud_service(text) and "en" not in own.get(key, {}):
                raise NameRuleError(
                    f"components/{component}/translations/en.json: {key} names the "
                    f"cloud service, add it to OWN_TEXTS:\n{text}"
                )
            unused_texts.discard((component, key))
            if rule.has_name(text):
                unused_prefixes -= {
                    (component, prefix)
                    for prefix in KEEP_KEYS.get(component, ())
                    if key == prefix or key.startswith(f"{prefix}.")
                }
        # English only has names that stay (such as the phone app), so the
        # translation does too, also when its word order hides that
        kept = {
            key
            for key, text in english.items()
            if is_kept_key(component, key)
            or (rule.has_name(text) and rule.brand(text) == text)
        }

        languages = {file.stem for file in folder.glob("*.json")}
        for language in sorted(languages.union(*own.values())):
            file = folder / f"{language}.json"
            before = {}
            if language in languages:
                before = dict(flatten(json.loads(file.read_text("utf-8"))))
            after = {}
            for path, text in before.items():
                key = ".".join(path)
                if key in own and language != "en":
                    continue
                after[path] = text if key in kept else rule.brand(text)
            for key, texts in own.items():
                if language in texts:
                    after[tuple(key.split("."))] = texts[language]
            if after != before:
                files += 1
                changed += sum(before.get(path) != text for path, text in after.items())
                file.write_text(
                    json.dumps(nest(after), ensure_ascii=False, indent=4),
                    encoding="utf-8",
                )

    for component, key in sorted(unused_texts | unused_prefixes):
        raise NameRuleError(
            f"components/{component}/translations/en.json: {key} no longer exists, "
            "update OWN_TEXTS or KEEP_KEYS"
        )
    return f"translations: {changed} texts in {files} files"


def rename_integrations(package: Path) -> str:
    """Rename the integrations themselves, line by line to keep the format."""
    changed = 0

    def change(match: re.Match[str]) -> str:
        nonlocal changed
        name = json.loads(match[2])
        if (new := rule.brand(name)) == name:
            return match[0]
        changed += 1
        return match[1] + json.dumps(new)

    files = [package / "generated/integrations.json"]
    files += sorted((package / "components").glob("*/manifest.json"))
    for file in files:
        before = file.read_text("utf-8")
        after = re.sub(r'("name": )("(?:[^"\\]|\\.)*")', change, before)
        if after != before and file.parent.name not in SKIP_COMPONENTS:
            file.write_text(after, encoding="utf-8")
    return f"integration names: {changed}"


def rename_services(package: Path) -> str:
    """Rename in the fields of actions.

    This is more than text: the network storage action selects its devices by
    their model, which is a name that changes in Python.
    """
    changed = 0
    for file in sorted((package / "components").glob("*/services.yaml")):
        before = file.read_text("utf-8")
        if (after := rule.brand(before)) != before:
            file.write_text(after, encoding="utf-8")
            changed += 1
    return f"services: {changed} files"


def user_strings(tree: ast.Module) -> Iterator[ast.Constant]:
    """Yield the strings of a module, without docstrings and log messages."""
    ignore: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            ignore.add(id(node.value))
        elif (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr in _LOG_METHODS
            and "log" in ast.unparse(node.func.value).lower()
        ):
            ignore.update(id(child) for child in ast.walk(node))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in ignore
        ):
            yield node


def rename_python_strings(source: str, file: str = "") -> tuple[str, int]:
    """Rename the product in all user strings, return the source and the count."""
    lines = source.encode().splitlines(keepends=True)
    offsets = [0]
    for line in lines:
        offsets.append(offsets[-1] + len(line))
    data = b"".join(lines)
    spans = sorted(
        (
            (
                offsets[node.lineno - 1] + node.col_offset,
                offsets[node.end_lineno - 1] + node.end_col_offset,
            )
            for node in user_strings(ast.parse(source))
            if "Home Assistant" in node.value
        ),
        reverse=True,
    )
    for start, end in spans:
        part = data[start:end].replace(b"Home Assistant", b"Power Pilot")
        data = data[:start] + part + data[end:]
    result = data.decode()
    if any("Home Assistant" in node.value for node in user_strings(ast.parse(result))):
        raise NameRuleError(
            f"{file}: a name is split over two lines, use an edit in apply.py"
        )
    return result, len(spans)


def rename_python(package: Path) -> str:
    """Rename the strings of the listed files."""
    for name, expected in PYTHON_FILES.items():
        file = package / name
        source, count = rename_python_strings(file.read_text("utf-8"), name)
        if count != expected:
            raise NameRuleError(
                f"{name}: {count} strings with the name, expected {expected}. Check "
                "the new ones and update PYTHON_FILES"
            )
        file.write_text(source, encoding="utf-8")
    return f"Python: {sum(PYTHON_FILES.values())} strings in {len(PYTHON_FILES)} files"


def apply(package: Path) -> Iterator[str]:
    """Apply everything, yield a summary."""
    yield rename_translations(package)
    yield rename_integrations(package)
    yield rename_services(package)
    yield rename_python(package)
