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

# Expects another user than root, which the image runs as
NOT_AS_ROOT = (
    "tests/helpers/test_system_info.py::test_get_system_info_supervisor_not_loaded"
)


def closest_tests(file: Path, source: Path) -> Path | None:
    """Return the tests of a file, or else those of the folder it is in."""
    path = Path("tests", *file.parts[1:])
    if path.parts[1] == "components":
        options = [Path(*path.parts[:3])]
    else:
        # helpers/trigger/state.py: test_state.py there, or helpers/test_trigger.py,
        # or all tests in helpers/trigger, and then the same one folder up
        options = [path.with_name(f"test_{path.stem.strip('_')}.py")]
        for folder in path.parents[:-2]:
            options += [folder.with_name(f"test_{folder.name}.py"), folder]
    return next((option for option in options if (source / option).exists()), None)


def tests_of(files: list[str], source: Path = SOURCE) -> set[str]:
    """Return the tests a fix changes, and the tests of what it changes.

    Only its own tests are not enough: they say nothing about what else broke.
    """
    own: set[Path] = set()
    others: dict[str, Path | None] = {}
    for name in files:
        file = Path(name)
        if name.startswith("tests/"):
            if file.parent.name == "snapshots":
                file = file.parent.parent / f"{file.stem}.py"
            elif file.parts[1] == "components" and not file.name.startswith("test_"):
                # Something that the tests of an integration share
                file = Path(*file.parts[:3])
            if file.name.startswith("test_") or file.parts[1] == "components":
                own.add(file)
        elif name.startswith("homeassistant/generated/"):
            continue  # CHECKS looks at these
        elif name.startswith("homeassistant/") and (
            file.suffix == ".py" or name.startswith("homeassistant/components/")
        ):
            others[name] = closest_tests(file, source)
    own = {file for file in own if (source / file).exists()}
    missing = [name for name, tests in others.items() if not tests]
    if not own and (code := [name for name in missing if name.endswith(".py")]):
        raise LookupError(f"no tests for {', '.join(code)}, add one to the fix")
    found = own | {tests for tests in others.values() if tests}
    # A folder has everything that is in it
    return {str(path) for path in found if found.isdisjoint(path.parents)}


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
        try:
            found = tests_of(fixes.changed_files(fix))
        except LookupError as err:
            print(f"{fix.name}: {err}", flush=True)
            failed.append(fix.name)
            continue
        # Without Python code there is nothing more to test than CHECKS did
        print(f"{fix.name}: {', '.join(sorted(found)) or 'no code'}", flush=True)
        tests |= found
    if tests:
        # Snapshots of the tests that do not run are unused, that is not an error
        command = ["pytest", "-q", "-p", "no:sugar", "--snapshot-warn-unused"]
        command += ["--numprocesses", "4", "--dist", "loadfile"]
        command += [f"--deselect={NOT_AS_ROOT}", *sorted(tests)]
        if subprocess.run(command, cwd=SOURCE, check=False).returncode:
            failed.append("tests")
    if failed:
        sys.exit(f"Our own fixes: {' and '.join(failed)} failed, see above")


if __name__ == "__main__":
    main(*sys.argv[1:])
