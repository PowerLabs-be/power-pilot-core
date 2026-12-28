#!/usr/bin/env python3
"""Run the checks and tests of Home Assistant for our own fixes.

usage: upstream.py <folder of this repository>

Runs in the image fixes-test: the code of the image with our fixes, and the
tests and tools of the source with the same fixes.
"""

from pathlib import Path
import subprocess
import sys

SOURCE = Path("/usr/src/homeassistant")
# These compare the code with files that are generated from it, such as the list of
# integrations. A fix that forgets those files would not work.
CHECKS = (
    ("script.hassfest", "--action", "validate"),
    ("script.gen_requirements_all", "validate"),
)


def tests_of(files: list[str], source: Path = SOURCE) -> set[str]:
    """Return the tests a fix changes, or else the tests of what it changes."""
    tests = set()
    for file in files:
        folder, _, rest = file.partition("/")
        if folder not in ("homeassistant", "tests"):
            continue
        path = Path("tests", rest)
        if path.parent.name == "snapshots":
            path = path.parent.parent / f"{path.stem}.py"
        if path.parts[1] == "components" and not path.name.startswith("test_"):
            # Code of an integration, or something that its tests share
            path = Path(*path.parts[:3])
        elif folder == "homeassistant":
            path = path.with_name(f"test_{path.name}")
        tests.add((folder, path))
    found = {(folder, path) for folder, path in tests if (source / path).exists()}
    own = {str(path) for folder, path in found if folder == "tests"}
    return own or {str(path) for _, path in found}


def main(repository: str) -> None:
    """Run everything, also after a failure."""
    sys.path.insert(0, f"{repository}/transform")
    import fixes

    failed = []
    for module, *options in CHECKS:
        result = subprocess.run(
            [sys.executable, "-m", module, *options],
            capture_output=True,
            cwd=SOURCE,
            check=False,
            text=True,
        )
        if result.returncode:
            print(result.stdout[-5000:], result.stderr[-5000:], flush=True)
            failed.append(module)

    tests: set[str] = set()
    for fix in fixes.fixes():
        found = tests_of(fixes.changed_files(fix))
        print(f"{fix.name}: {', '.join(sorted(found)) or 'NO TESTS'}", flush=True)
        tests |= found
    if tests:
        # Snapshots of the tests that do not run are unused, that is not an error
        command = ["pytest", "-q", "-p", "no:sugar", "--snapshot-warn-unused"]
        command += ["--numprocesses", "4", "--dist", "loadfile", *sorted(tests)]
        if subprocess.run(command, cwd=SOURCE, check=False).returncode:
            failed.append("tests")
    if failed:
        sys.exit(f"Our own fixes: {' and '.join(failed)} failed, see above")


if __name__ == "__main__":
    main(*sys.argv[1:])
