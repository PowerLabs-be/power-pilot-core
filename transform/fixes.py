"""Apply our own fixes to the official Home Assistant Core tree.

usage: fixes.py <tree>

Runs inside the image build, before apply.py. A fix is a patch in fixes/, made
with fixes.sh for the source of Home Assistant. The image differs from that:
it has no tests, its English texts were copied from strings.json, and the
libraries of all integrations are installed already. So a patch alone could
change nothing, or make Core download a library at every start.
"""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).parent))

import names

FIXES = Path(__file__).parent.parent / "fixes"
OVERLAYS = [path for path in sorted(names.OVERLAY.iterdir()) if path.is_dir()]
# What the official image has next to the package `homeassistant`
REQUIREMENTS = ("requirements.txt", "requirements_all.txt", "pyproject.toml")
# In the official image too, but outside the tree. A fix would do nothing.
OUT_OF_REACH = ("Dockerfile", "machine/", "rootfs/")
_REFERENCE = re.compile(r"\[%key:(.+?)%\]")
# The part of a patch above the changes of one file. A file that only moves has
# no index line, git changes nothing in it.
_RESULT = re.compile(
    r"^diff --git a/.+ b/(.+)\n(?:(?!diff --git ).+\n)*?index [0-9a-f]+\.\.([0-9a-f]+)",
    re.MULTILINE,
)

type Texts = dict[tuple[str, ...], str]


class FixError(Exception):
    """One of our own fixes needs attention."""


def fixes() -> list[Path]:
    """Return our fixes, in the order they are applied."""
    return sorted(FIXES.glob("*.patch"))


def changed_files(fix: Path) -> list[str]:
    """Return the files that a fix changes, with their path in the source."""
    result = subprocess.run(
        ["git", "apply", "--numstat", "-z", fix],
        capture_output=True,
        check=True,
        text=True,
    )
    return [line.split("\t")[2] for line in result.stdout.split("\0") if line]


def check_result(root: Path, fix: Path, files: list[str]) -> None:
    """Stop when a file is not exactly what it was when the fix was saved.

    Git looks at a few lines around a change, and Home Assistant repeats a lot
    of code. So a fix can land in the wrong function without an error.
    """
    for file, expected in _RESULT.findall(fix.read_text("utf-8")):
        if file not in files:
            continue
        found = "0" * 40  # A file that the fix removes
        if (path := root / file).exists():
            content = path.read_bytes()
            found = hashlib.sha1(b"blob %d\0%b" % (len(content), content)).hexdigest()
        if not found.startswith(expected):  # A patch from GitHub has short ids
            raise FixError(
                f"{fix.name} was not made for this version: {file} is not what it was "
                "when the fix was saved. See ./fixes.sh check, then open and save it"
            )


def changed_by(message: str) -> str | None:
    """Return the fix that changes the file an error starts with."""
    file = message.partition(":")[0]
    # The translations in the image are made from this file
    source = "homeassistant/" + re.sub("/translations/.*", "/strings.json", file)
    return next((fix.name for fix in fixes() if source in changed_files(fix)), None)


def apply_fix(root: Path, fix: Path) -> list[str]:
    """Apply one fix, return the files that it changes in the image."""
    files = changed_files(fix)
    if lost := [file for file in files if file.startswith(OUT_OF_REACH)]:
        raise FixError(f"{fix.name} changes {lost[0]}, which a fix cannot do")
    # apply.py replaces these integrations
    ours = tuple(f"homeassistant/components/{path.name}/" for path in OVERLAYS)
    used = [
        file
        for file in files
        if (file.startswith("homeassistant/") and not file.startswith(ours))
        or file in REQUIREMENTS
    ]
    if not used:
        raise FixError(f"{fix.name} changes nothing in the image: {', '.join(files)}")
    includes = [f"--include={file}" for file in ("homeassistant/*", *REQUIREMENTS)]
    command = ["git", "apply", *includes, fix]
    if subprocess.run(command, cwd=root, check=False).returncode:
        raise FixError(f"{fix.name} does not fit, see ./fixes.sh check")
    check_result(root, fix, used)
    print(f"fixes: {fix.name}, {len(used)} of {len(files)} files are in the image")
    return used


def read_texts(file: Path) -> Texts:
    """Return the texts in a file."""
    return dict(names.flatten(json.loads(file.read_text("utf-8"))))


def english_texts(package: Path) -> Texts:
    """Return the English texts of all integrations, as users see them."""
    texts = read_texts(package / "strings.json")
    integrations: Texts = {}
    for file in package.glob("components/*/strings.json"):
        for path, text in read_texts(file).items():
            integrations["component", file.parent.name, *path] = text
    texts |= integrations

    def fill(text: str) -> str:
        """Replace the references to other texts."""
        return _REFERENCE.sub(lambda key: fill(texts[tuple(key[1].split("::"))]), text)

    try:
        return {path: fill(text) for path, text in integrations.items()}
    except KeyError as err:
        raise FixError(f"no text for [%key:{'::'.join(err.args[0])}%]") from err


def update_texts(package: Path, before: Texts, after: Texts) -> None:
    """Bring changed English texts into the translations.

    Other languages lose the old text and show English, because the old text may
    be wrong now. Home Assistant does the same until somebody translates it.
    """
    changed = sorted({path for path, _ in before.items() ^ after.items()})
    for component in sorted({path[1] for path in changed}):
        folder = package / "components" / component / "translations"
        folder.mkdir(exist_ok=True)
        english = folder / "en.json"
        files = {file: read_texts(file) for file in folder.glob("*.json")}
        current = files.setdefault(english, {})
        # The image can be ahead of its source, then the translations are too
        new = {
            path[2:]: after.get(path)
            for path in changed
            if path[1] == component and after.get(path) != current.get(path[2:])
        }
        for file, texts in files.items():
            for path, text in new.items():
                texts.pop(path, None)
                if file == english and text is not None:
                    texts[path] = text
            file.write_text(json.dumps(names.nest(texts), indent=4), encoding="utf-8")
        print(f"fixes: {len(new)} texts of {component}")


def install_requirements(root: Path, wanted: set[str]) -> None:
    """Install the libraries that changed, like the official image does.

    All other libraries are in the same command. So one that does not fit with
    the rest of Home Assistant is an error here, and not later on a device.
    """
    command = ["uv", "pip", "install", "--no-build", *sorted(wanted)]
    command += ["-r", root / "requirements.txt", "-r", root / "requirements_all.txt"]
    if subprocess.run(command, cwd=root.parent, check=False).returncode:
        raise FixError(
            "a library cannot be installed, the lines above say which. Either there is "
            "no ready-made package for the processor of this machine, or two versions "
            "of it are wanted: manifest.json, requirements_all.txt and "
            "package_constraints.txt must agree"
        )


def main(root: str) -> None:
    """Apply everything."""
    tree = Path(root)
    package = tree / "homeassistant"
    manifests = [overlay / "manifest.json" for overlay in OVERLAYS]
    if fixes():
        before = english_texts(package)
        for fix in fixes():
            files = apply_fix(tree, fix)
            manifests += [tree / file for file in files if "/manifest.json" in file]
        update_texts(package, before, english_texts(package))
    wanted = {
        requirement
        for manifest in manifests
        if manifest.exists()
        for requirement in json.loads(manifest.read_text()).get("requirements", [])
    }
    if fixes() or wanted:
        install_requirements(tree, wanted)
    print(f"fixes: {len(fixes())} applied")


if __name__ == "__main__":
    try:
        main(*sys.argv[1:])
    except FixError as err:
        sys.exit(f"fixes: {err}")
