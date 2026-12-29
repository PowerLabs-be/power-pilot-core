"""Check a finished Power Pilot Core tree. Any finding fails the build.

usage: gate.py <tree> <pins.json> [--skip-frontend-names]

The transform handles what it knows. This looks at the result without knowing
the edits, so it also finds texts that are new in a Home Assistant release.
"""

import ast
from collections.abc import Iterator
import importlib.metadata
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).parent))

import fixes
import names

# Files that may name the maker of the hardware (and link to its support pages),
# or that need the old name to recognize something. Everything else must go.
ALLOWED_FILES = (
    "components/homeassistant_connect_zbt2/",
    "components/homeassistant_green/",
    "components/homeassistant_sky_connect/",
    "components/homeassistant_yellow/",
    "components/zwave_js/",
    # Compares the title of an old entry
    "components/xbox/__init__.py",
)
# The only server of the cloud service that is still contacted
ALLOWED_HOSTS = {"components/power_pilot/const.py": {"account-link.nabucasa.com"}}
_HOST = re.compile(r"[\w.-]*nabu\.?casa\.\w+")
# "l'Home Assistant" can not become "l'Power Pilot". The name rule makes "de" of
# "d'", but Italian says "di". The frontend has the same check.
_WRONG_WORD = re.compile(r"\w['’]+Power[ \u00a0-]Pilot")
_WRONG_WORD_ITALIAN = re.compile(r"\bde Power[ \u00a0-]Pilot", re.IGNORECASE)
_TEXT_FILES = (".html", ".json", ".yaml", ".md", ".txt")


def _strings(tree: ast.Module) -> Iterator[tuple[int, str]]:
    """Yield all strings except docstrings, with f-strings in one piece."""
    docstrings: set[int] = set()
    inside: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            docstrings.add(id(node.value))
        elif isinstance(node, ast.JoinedStr):
            inside.update(id(part) for part in node.values)
            yield (
                node.lineno,
                "".join(
                    part.value if isinstance(part, ast.Constant) else "{}"
                    for part in node.values
                ),
            )
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and id(node) not in docstrings | inside
        ):
            yield node.lineno, node.value


def check_python(package: Path) -> Iterator[str]:
    """No string names the cloud service, also when it is split over lines."""
    for path in sorted(package.rglob("*.py")):
        file = path.relative_to(package).as_posix()
        source = path.read_text("utf-8")
        if file.startswith(ALLOWED_FILES) or not re.search(
            r"(?i)nabu|assis|pilot", source
        ):
            continue
        for line, text in _strings(ast.parse(source)):
            hosts = set(_HOST.findall(text)) - ALLOWED_HOSTS.get(file, set())
            if hosts:
                yield f"{file}:{line}: contacts or links to {', '.join(sorted(hosts))}"
            if names.rule.names_cloud_service(_HOST.sub("", text)):
                yield f"{file}:{line}: names the cloud service: {text[:120]!r}"


def check_translations(package: Path) -> Iterator[str]:
    """No language names the cloud service or the old product name."""
    count = 0
    for path in sorted(package.glob("components/*/translations/*.json")):
        component = path.parent.parent.name
        file = path.relative_to(package).as_posix()
        english = dict(
            names.walk(json.loads((path.parent / "en.json").read_text("utf-8")))
        )
        for key, text in names.walk(json.loads(path.read_text("utf-8"))):
            count += 1
            if names.rule.names_cloud_service(text):
                yield f"{file}: {key} names the cloud service"
            if _WRONG_WORD.search(text) or (
                path.stem == "it" and _WRONG_WORD_ITALIAN.search(text)
            ):
                yield (
                    f"{file}: {key} has a wrong word before the name, write our "
                    f"own text in OWN_TEXTS in transform/names.py: {text[:80]!r}"
                )
            if (
                component not in names.SKIP_COMPONENTS
                and not names.is_kept_key(component, key)
                and names.rule.brand(text) != text
                # The translation follows English, see rename_translations
                and not names.rule.has_name(english.get(key, ""))
            ):
                yield f"{file}: {key} still has the old name: {text[:80]!r}"
    if count < 1_000_000:
        yield f"only {count} translated texts found, the base image is not complete"


def check_other_files(package: Path) -> Iterator[str]:
    """No manifest, service or blueprint names the cloud service."""
    for path in sorted(package.rglob("*")):
        # strings.json is the source of the translations and not used at runtime
        if path.suffix not in _TEXT_FILES or path.name == "strings.json":
            continue
        file = path.relative_to(package).as_posix()
        if path.parent.name == "translations" or file.startswith(ALLOWED_FILES):
            continue
        text = path.read_text("utf-8")
        if names.rule.names_cloud_service(text) or _HOST.search(text):
            yield f"{file}: names the cloud service"
        if path.name == "services.yaml" and names.rule.brand(text) != text:
            yield f"{file}: still has the old name"


def check_shim(package: Path) -> Iterator[str]:
    """The shim has everything that other integrations use from it."""
    shim = ast.parse((package / "components/cloud/__init__.py").read_text("utf-8"))
    available = {
        element.value
        for node in shim.body
        if isinstance(node, ast.Assign) and ast.unparse(node.targets[0]) == "__all__"
        for element in node.value.elts
    }
    users = 0
    for path in sorted(package.rglob("*.py")):
        file = path.relative_to(package).as_posix()
        if file.startswith("components/cloud/"):
            continue
        source = path.read_text("utf-8")
        if "cloud" not in source:
            continue
        used: set[str] = set()
        module = False
        nodes = list(ast.walk(ast.parse(source)))
        for node in nodes:
            if not isinstance(node, ast.ImportFrom):
                continue
            if node.module == "homeassistant.components":
                module |= any(
                    alias.name == "cloud" and alias.asname is None
                    for alias in node.names
                )
                if any(alias.name == "cloud" and alias.asname for alias in node.names):
                    yield f"{file}: imports cloud under another name, not checked"
            elif node.module == "homeassistant.components.cloud":
                used.update(alias.name for alias in node.names)
            elif (node.module or "").startswith("homeassistant.components.cloud."):
                yield f"{file}: imports {node.module}, which the shim does not have"
        if module:
            used.update(
                node.attr
                for node in nodes
                if isinstance(node, ast.Attribute)
                and isinstance(node.value, ast.Name)
                and node.value.id == "cloud"
            )
        users += bool(used)
        if missing := used - available:
            yield f"{file}: uses {', '.join(sorted(missing))}, add it to the shim"
    if users < 10:
        yield f"only {users} integrations use the shim, is it still needed?"


def check_frontend(pins: dict, skip_names: bool) -> Iterator[str]:
    """Our frontend is installed, complete and made for this Core."""
    version = importlib.metadata.version("home-assistant-frontend")
    if version != pins["frontend"]:
        yield f"frontend {version} is installed, pins.json wants {pins['frontend']}"
    folder = Path(
        importlib.metadata.distribution("home-assistant-frontend").locate_file(
            "hass_frontend"
        )
    )
    index = folder / "index.html"
    if not index.is_file():
        yield "the frontend has no index.html"
        return
    if not list(folder.glob("static/translations/nl-*.json")):
        yield "the frontend has no Dutch translation"
    if skip_names:
        return
    title = re.search(r"<title>(.*?)</title>", index.read_text("utf-8"))
    if not title or title[1] != "Power Pilot":
        yield f"the title of the frontend is {title and title[1]!r}"
    # The frontend recognizes updates by the titles Core gives them
    missing = {
        "Power Pilot Core",
        "Power Pilot Supervisor",
        "Power Pilot Operating System",
    }
    for file in folder.glob("frontend_latest/*.js"):
        text = file.read_text("utf-8")
        missing -= {name for name in missing if f'"{name}"' in text}
        if not missing:
            break
    if missing:
        yield f"the frontend does not know these updates: {sorted(missing)}"


def check_pin(package: Path, pins: dict) -> Iterator[str]:
    """The frontend belongs to this Core version."""
    manifest = json.loads(
        (package / "components/frontend/manifest.json").read_text("utf-8")
    )
    wanted = manifest["requirements"][0].partition("==")[2]
    if not re.fullmatch(rf"{re.escape(wanted)}\+pp\d+", pins["frontend"]):
        yield f"Core {pins['core']} needs frontend {wanted}+ppN, not {pins['frontend']}"


def main(root: str, pins_file: str, *options: str) -> int:
    """Run all checks."""
    package = Path(root) / "homeassistant"
    pins = json.loads(Path(pins_file).read_text())
    findings = [
        *check_pin(package, pins),
        *check_python(package),
        *check_translations(package),
        *check_other_files(package),
        *check_shim(package),
    ]
    if "--without-frontend" not in options:
        findings += check_frontend(pins, "--skip-frontend-names" in options)
    for finding in findings:
        fix = fixes.changed_by(finding)
        ours = f" (changed by our own fix {fix})" if fix else ""
        print(f"gate: {finding}{ours}", file=sys.stderr)
    print(f"gate: {len(findings)} findings")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main(*sys.argv[1:]))
