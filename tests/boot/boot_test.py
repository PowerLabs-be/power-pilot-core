#!/usr/bin/env python3
"""Start the finished image the way a user does, and check what it does.

usage: boot_test.py <image> <official image>

1. The official image makes a new installation. It gets history, a phone, and
   everything a user of the cloud service has (seed.py).
2. Our image starts on that same folder, twice, and once in recovery mode.
3. Our image makes a new installation on a simulated Supervisor.

All containers are on a Docker network without internet. A DNS server on it
writes down which servers Core looks for (world.py). Needs only Docker.
"""

import json
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

HERE = Path(__file__).resolve().parent
PINS = json.loads((HERE.parent.parent / "pins.json").read_text())
CONFIGURATION = """\
default_config:

cloud:
  mode: production
  alexa:
    filter:
      include_domains: [light]
"""
COUNT_STATES = """\
import sqlite3
database = sqlite3.connect("/config/home-assistant_v2.db")
print(database.execute("select count(*) from states").fetchone()[0])
"""
READ_FILES = """\
import json, pathlib
storage = pathlib.Path("/config/.storage")
print(json.dumps({
    "entries": json.loads(
        (storage / "core.config_entries").read_text()
    )["data"]["entries"],
    "way_back": (storage / "cloud").exists()
    and pathlib.Path("/config/.cloud/production_auth.json").exists(),
}))
"""


class Checks:
    """Collect results, so one run shows everything that is wrong."""

    def __init__(self) -> None:
        """Initialize."""
        self.failed: list[str] = []
        self.count = 0

    def that(self, ok: object, text: str, detail: object = "") -> None:
        """Record one check."""
        self.count += 1
        print(f"  {'ok  ' if ok else 'FAIL'} {text}")
        if not ok:
            print(f"       {str(detail)[:1500]}")
            self.failed.append(text)


class World:
    """The containers, network and volumes of one run."""

    def __init__(self) -> None:
        """Initialize."""
        self.name = f"pp-test-boot-{uuid.uuid4().hex[:8]}"
        self.containers: list[str] = []
        self.volumes: list[str] = []
        self.folder = HERE.parent.parent / "out" / self.name
        self.folder.mkdir(parents=True)

    def docker(self, *args: str, check: bool = True) -> str:
        """Run a docker command and return its output."""
        result = subprocess.run(
            ["docker", *args], capture_output=True, text=True, check=False
        )
        if check and result.returncode:
            raise RuntimeError(
                f"docker {' '.join(args)}\n{result.stdout}{result.stderr}"
            )
        return result.stdout.strip()

    def volume(self, name: str) -> str:
        """Create a volume."""
        volume = f"{self.name}-{name}"
        self.docker("volume", "create", volume)
        self.volumes.append(volume)
        return volume

    def start_services(self, image: str) -> None:
        """Start DNS, account linking and the Supervisor."""
        self.docker("network", "create", "--internal", self.name)
        self.shared = self.volume("shared")
        name = f"{self.name}-world"
        self.containers.append(name)
        self.docker(
            *("run", "--detach", "--name", name, "--network", self.name),
            *("--volume", f"{self.shared}:/shared", "--volume", f"{HERE}:/test:ro"),
            *("--entrypoint", "python3", image, "/test/world.py"),
        )
        for _ in range(60):
            if address := self.docker(
                "exec", name, "cat", "/shared/address", check=False
            ):
                break
            time.sleep(0.5)
        else:
            raise RuntimeError(self.docker("logs", name, check=False))
        self.address = address
        (self.folder / "resolv.conf").write_text(
            f"nameserver {address}\noptions timeout:1 attempts:1\n"
        )

    def on_volume(self, image: str, config: str, *command: str) -> str:
        """Run a command on the config volume while Core is stopped."""
        return self.docker(
            *("run", "--rm", "--name", f"{self.name}-volume", "--network", "none"),
            *("--volume", f"{config}:/config", "--volume", f"{HERE}:/test:ro"),
            *("--entrypoint", command[0], image, *command[1:]),
        )

    def write_configuration(self, image: str, config: str, text: str) -> None:
        """Write configuration.yaml."""
        script = (
            "import sys; open('/config/configuration.yaml', 'w').write(sys.argv[1])"
        )
        self.on_volume(image, config, "python3", "-c", script, text)

    def start_core(self, image: str, config: str, name: str, *options: str) -> str:
        """Start a Core."""
        container = f"{self.name}-{name}"
        self.containers.append(container)
        self.docker(
            *("run", "--detach", "--name", container, "--network", self.name),
            *("--volume", f"{config}:/config", "--volume", f"{HERE}:/test:ro"),
            *("--volume", f"{self.shared}:/shared:ro"),
            *("--volume", f"{self.folder}/resolv.conf:/etc/resolv.conf:ro"),
            *("--env", "REQUESTS_CA_BUNDLE=/shared/ca.pem", "--env", "TZ=UTC"),
            *options,
            image,
        )
        self.core = container
        return container

    def probe(self, action: str) -> dict:
        """Run an action of probe.py in the current Core."""
        try:
            output = self.docker(
                "exec", self.core, "python3", "-P", "/test/probe.py", action
            )
        except RuntimeError:
            print(self.docker("logs", "--tail", "80", self.core, check=False))
            raise
        return json.loads(output.splitlines()[-1])

    def stop_core(self) -> str:
        """Stop the current Core like the Supervisor does and return its log."""
        self.docker("stop", "--time", "120", self.core)
        # The s6 log goes to stderr
        result = subprocess.run(
            ["docker", "logs", self.core], capture_output=True, text=True, check=False
        )
        log = result.stdout + result.stderr
        (self.folder / f"{self.core}.log").write_text(log)
        return log

    def requests(self, name: str) -> list[dict]:
        """Return what world.py wrote down."""
        lines = self.docker(
            "exec",
            f"{self.name}-world",
            "sh",
            "-c",
            f"cat /shared/{name}.jsonl || true",
        )
        return [json.loads(line) for line in lines.splitlines()]

    def close(self) -> None:
        """Remove everything this run made."""
        for container in self.containers:
            self.docker("rm", "--force", container, check=False)
        for volume in self.volumes:
            self.docker("volume", "rm", "--force", volume, check=False)
        self.docker("network", "rm", self.name, check=False)


def log_errors(report: dict) -> list[str]:
    """Return errors that are not caused by the missing internet."""
    ours = re.compile(
        r"power_pilot|components\.cloud|bootstrap|homeassistant\.setup|loader"
        r"|components\.(?:hassio|analytics|brands|homeassistant_alerts|conversation"
        r"|assist_pipeline|backup|mobile_app|labs)"
    )
    return [
        f"{item['name']}: {item['message']} {item['exception']}"
        for item in report["log"]
        if item["level"] in ("ERROR", "CRITICAL") and ours.search(item["name"])
    ]


def check_exceptions(checks: Checks, log: str) -> None:
    """Our code is not part of any traceback. Others fail without internet."""
    found = [
        part
        for part in log.split("Traceback (most recent call last):")[1:]
        if re.search(r"components/(?:cloud|power_pilot)/", part)
    ]
    checks.that(not found, "no exceptions from our code", "\n".join(found))


def check_common(checks: Checks, report: dict) -> None:
    """Check what must be true at every start."""
    components = report["config"]["components"]
    checks.that(
        not [c for c in components if c == "cloud" or c.startswith("cloud.")],
        "cloud is not loaded",
    )
    checks.that("power_pilot" in components, "power_pilot is loaded")
    checks.that(
        report["config"]["version"] == IMAGE_VERSION, "version", report["config"]
    )
    checks.that(
        report["manifest"]["name"] == "Power Pilot", "name of the installed web app"
    )
    checks.that(
        report["manifest"]["theme_color"] == "#00a090",
        "color of the installed web app",
        report["manifest"]["theme_color"],
    )
    checks.that(
        all(
            icon["status"] == 200 and icon["size"] > 500
            for icon in report["icons"].values()
        ),
        "own icons without internet",
        report["icons"],
    )
    checks.that(
        set(report["assets"].values()) == {200}, "frontend is served", report["assets"]
    )
    # Browsers keep the images of Home Assistant for a month, at its own addresses
    paths = {path.rpartition("/")[0] for path in report["assets"]}
    checks.that(
        "/static/power-pilot/icons" in paths and "/static/images" not in str(paths),
        "the web app has images at our own address",
        paths,
    )
    states = {state["entity_id"]: state for state in report["states"]}
    agent = states.get("conversation.home_assistant", {"attributes": {}})
    checks.that(
        agent["attributes"].get("friendly_name") == "Power Pilot",
        "the voice agent keeps its ID and has our name",
        agent,
    )
    checks.that(
        not {feature["domain"] for feature in report["labs"]["features"]}
        & {"analytics", "cloud"},
        "no previews of removed services",
        report["labs"],
    )
    names = re.compile(r"Nabu ?Casa|(?:Home Assistant|Power Pilot) (?:Cloud|Link)\b")
    for part in ("entries", "pipelines", "entities", "states", "users", "issues"):
        found = names.findall(json.dumps(report[part]))
        checks.that(not found, f"no name of the cloud service in {part}", found)
    alerts = [i for i in report["issues"] if i["domain"] == "homeassistant_alerts"]
    checks.that(
        alerts
        and alerts[0]["translation_placeholders"]
        == {
            "title": "Update Power Pilot",
            "description": "cloud service and the Home Assistant Companion app changed. "
            "Read https://www.home-assistant.io/x",
        },
        "alerts are shown with our name",
        alerts,
    )
    checks.that(
        not report["notifications"], "no notifications", report["notifications"]
    )
    checks.that(
        not log_errors(report), "no errors in the log", "\n".join(log_errors(report))
    )


def check_migrated(checks: Checks, report: dict) -> None:
    """Check the installation that had everything of the cloud service."""
    entries = {entry["domain"]: entry for entry in report["entries"]}
    checks.that("cloud" not in entries, "cloud entry is gone")
    checks.that(
        entries["netatmo"]["title"] == "Netatmo",
        "linked entry has a normal title",
        entries["netatmo"],
    )
    checks.that(
        not [e for e in report["entities"] if e["platform"] == "cloud"],
        "cloud entities are gone",
    )
    pipelines = {p["name"]: p for p in report["pipelines"]["pipelines"]}
    checks.that(
        sorted(pipelines) == ["Home Assistant", "Power Pilot", "Power Pilot 1"],
        "each voice assistant has its own name",
        report["pipelines"],
    )
    migrated = pipelines.get("Power Pilot", {})
    checks.that(
        migrated.get("id") == report["pipelines"]["preferred_pipeline"],
        "the preferred voice assistant stays preferred",
        report["pipelines"],
    )
    checks.that(
        migrated.get("stt_engine") is None
        and migrated.get("tts_engine") is None
        and migrated.get("language") == "nl",
        "its cloud speech engines are gone, its language stays",
        migrated,
    )
    checks.that(
        report["ai_task"]["gen_data_entity_id"] is None,
        "AI tasks forget the cloud entity",
        report["ai_task"],
    )
    backup = report["backup"]["config"]
    checks.that(
        backup["create_backup"]["agent_ids"] == ["backup.local"]
        and "cloud.cloud" not in backup["agents"],
        "backups go to this device",
        backup,
    )
    checks.that(
        backup["create_backup"]["password"] == "abcd-efgh", "backup password is kept"
    )
    checks.that(
        len([u for u in report["users"] if not u["system_generated"]]) == 1
        and not [u for u in report["users"] if u["id"] == "c10d" * 8],
        "only the system user of the cloud is gone",
        report["users"],
    )
    checks.that(
        [u["name"] for u in report["users"] if "Content" in (u["name"] or "")]
        == ["Power Pilot Content"],
        "the system user for images has our name",
        report["users"],
    )
    checks.that(
        report["history"][:5] == ["1", "2", "3", "4", "5"],
        "history is kept",
        report["history"],
    )


def issue_ids(report: dict) -> set[str]:
    """Return the issues of our own integration and of backups."""
    return {
        issue["issue_id"]
        for issue in report["issues"]
        if issue["domain"] in ("backup", "power_pilot")
    }


def test_migration(world: World, checks: Checks, image: str, official: str) -> None:
    """Move an existing installation to our image."""
    config = world.volume("config")
    world.write_configuration(official, config, CONFIGURATION)

    print("Official image: new installation")
    world.start_core(official, config, "official")
    checks.that(
        "cloud" in world.probe("onboard")["components"],
        "the test itself: cloud loads here",
    )
    world.probe("fill")
    world.stop_core()
    world.on_volume(official, config, "python3", "/test/seed.py")
    before = int(world.on_volume(official, config, "python3", "-c", COUNT_STATES))
    world.docker("exec", f"{world.name}-world", "sh", "-c", "rm -f /shared/*.jsonl")

    for boot in ("first", "second"):
        print(f"Our image: {boot} start on the existing installation")
        world.start_core(image, config, boot)
        report = world.probe("report")
        check_common(checks, report)
        check_migrated(checks, report)
        checks.that(
            issue_ids(report)
            == {"backup_moved_to_device", "voice_assistants_without_speech"},
            "two notices, about the backups and the voice assistant",
            report["issues"],
        )
        notice = "voice_assistants_without_speech"
        names = [
            issue["translation_placeholders"]["assistants"]
            for issue in report["issues"]
            if issue["issue_id"] == notice
        ]
        key = f"component.power_pilot.issues.{notice}.fix_flow.step.confirm.description"
        checks.that(
            names == ["Power Pilot, Power Pilot 1"]
            and "Pilot: {assistants}." in report["issue_texts"].get(key, ""),
            "the notice names the voice assistants",
            (names, report["issue_texts"]),
        )
        if boot == "first":
            check_sign_in(checks, world.probe("sign_in"))
        else:
            results = world.probe("confirm_issues")
            checks.that(
                [result["end"]["type"] for result in results] == ["create_entry"] * 2
                and not issue_ids(world.probe("report")),
                "the notices go away when they are confirmed",
                results,
            )
        log = world.stop_core()
        check_exceptions(checks, log)

    files = world.on_volume(image, config, "python3", "-c", READ_FILES)
    stored = json.loads(files)
    entries = {entry["domain"]: entry for entry in stored["entries"]}
    checks.that(
        entries["netatmo"]["data"]["token"]["access_token"] == "fresh"
        and entries["netatmo"]["data"]["auth_implementation"] == "cloud",
        "an existing link refreshes by itself",
        entries["netatmo"],
    )
    checks.that(
        "cloudhook_url" not in entries["mobile_app"]["data"],
        "the phone no longer uses a cloud address",
    )
    checks.that(
        stored["way_back"], "the files of the cloud integration are still there"
    )
    after = int(world.on_volume(image, config, "python3", "-c", COUNT_STATES))
    checks.that(after >= before > 0, "the database only grows", (before, after))

    print("Our image: recovery mode")
    world.write_configuration(image, config, CONFIGURATION + "\nbroken: [\n")
    world.start_core(image, config, "recovery")
    report = world.probe("report")
    checks.that(report["config"]["recovery_mode"], "recovery mode is active")
    checks.that("cloud" not in report["config"]["components"], "cloud is not loaded")
    world.stop_core()

    asked = {item["name"] for item in world.requests("dns")}
    forbidden = {
        name
        for name in asked
        if re.search(r"nabu|analytics|device-database", name)
        and name != "account-link.nabucasa.com"
    }
    checks.that(not forbidden, "no contact with the cloud or analytics", forbidden)
    print("       servers that were looked up:", ", ".join(sorted(asked)))
    refreshed = [item["service"] for item in world.requests("account_link")]
    checks.that(
        refreshed.count("netatmo") == 1,
        "account linking only refreshes, and only when needed",
        refreshed,
    )


def check_sign_in(checks: Checks, result: dict) -> None:
    """Check that no new link is offered and that the reason is clear."""
    texts = result["texts"]
    for step, reason, domain in (
        ("reauth_spotify", "account_link_ended", "power_pilot"),
        ("new_watts", "account_link_only", "power_pilot"),
        ("new_abrp", "cloud_not_enabled", None),
    ):
        answer = result[step]
        key = f"component.{domain or 'abrp'}.config.abort.{reason}"
        checks.that(
            answer.get("type") == "abort"
            and answer.get("reason") == reason
            and answer.get("translation_domain") == domain
            and "onlinedienst" in texts.get(key, ""),
            f"{step} ends with a clear message",
            (answer, texts.get(key)),
        )
    checks.that(
        result["new_spotify"].get("reason") == "missing_credentials",
        "new_spotify asks for own credentials",
        result["new_spotify"],
    )


def test_new_installation(world: World, checks: Checks, image: str) -> None:
    """Make a new installation on a Power Pilot OS."""
    print("Our image: new installation on a Supervisor")
    config = world.volume("new")
    options = (
        *("--env", f"SUPERVISOR={world.address}", "--env", "SUPERVISOR_TOKEN=test"),
        *("--env", "HASSIO_TOKEN=test"),
    )
    # With a Supervisor the port is 80 unless it is configured
    world.write_configuration(
        image, config, "default_config:\n\nhttp:\n  server_port: 8123\n"
    )
    world.start_core(image, config, "new", *options)
    world.probe("onboard")
    report = world.probe("report")
    check_common(checks, report)
    checks.that(
        [p["name"] for p in report["pipelines"]["pipelines"]] == ["Power Pilot"],
        "name of the voice assistant",
        report["pipelines"],
    )
    states = {state["entity_id"]: state["attributes"] for state in report["states"]}
    for entity_id, title in (
        ("update.home_assistant_core_update", "Power Pilot Core"),
        ("update.home_assistant_supervisor_update", "Power Pilot Supervisor"),
        (
            "update.home_assistant_operating_system_update",
            "Power Pilot Operating System",
        ),
    ):
        checks.that(
            states.get(entity_id, {}).get("title") == title,
            f"{entity_id} is {title}",
            [e for e in states if e.startswith("update.")],
        )
    checks.that(
        states["update.home_assistant_core_update"]["release_url"]
        == "https://github.com/PowerLabs-be/power-pilot-core/releases/tag/pp-2026.12.4.1",
        "release notes are ours",
    )
    hassio = [i for i in report["issues"] if i["domain"] == "hassio"]
    checks.that(not hassio, "no repair about our own version file and image", hassio)
    result = world.probe("supervisor")
    checks.that(
        result["health"].get("supported") is True, "system health: supported", result
    )
    checks.that(
        result["error"]["error"]["message"].startswith("Power Pilot Core has no"),
        "errors of the Supervisor have our name",
        result["error"],
    )
    calls = [
        item
        for item in world.requests("supervisor")
        if item["path"] == "supervisor/options" and "diagnostics" in item["body"]
    ]
    checks.that(
        calls and json.loads(calls[-1]["body"]) == {"diagnostics": False},
        "crash reports of the Supervisor are turned off",
        calls,
    )
    world.docker(
        "exec",
        world.core,
        "curl",
        "-sf",
        "--data",
        "docker_version",
        f"http://{world.address}/test/unsupported",
    )
    world.probe("back_up_to_cloud")
    log = world.stop_core()
    check_exceptions(checks, log)

    print("Our image: a real problem on that Supervisor")
    world.start_core(image, config, "unsupported", *options)
    report = world.probe("report")
    hassio = {i["issue_id"] for i in report["issues"] if i["domain"] == "hassio"}
    checks.that(
        hassio == {"unsupported_system_docker_version"},
        "a real reason is shown",
        hassio,
    )
    checks.that(
        isinstance(world.probe("supervisor")["health"].get("supported"), dict),
        "system health: not supported",
    )
    checks.that(
        report["backup"]["config"]["create_backup"]["agent_ids"] == ["hassio.local"]
        and issue_ids(report) == {"backup_moved_to_device"},
        "backups go to the Supervisor",
        (report["backup"], report["issues"]),
    )
    world.stop_core()


def main() -> int:
    """Run everything."""
    global IMAGE_VERSION  # noqa: PLW0603
    image, official = sys.argv[1:3]
    world, checks = World(), Checks()
    label = '{{index .Config.Labels "io.hass.version"}}'
    IMAGE_VERSION = world.docker("inspect", "--format", label, image)
    wanted = PINS["core"] + (f".{PINS['rebuild']}" if PINS["rebuild"] else "")
    checks.that(wanted == IMAGE_VERSION, "version label", IMAGE_VERSION)
    try:
        world.start_services(image)
        test_migration(world, checks, image, official)
        test_new_installation(world, checks, image)
    finally:
        world.close()
    print(f"{checks.count - len(checks.failed)} of {checks.count} checks passed")
    print(f"logs: {world.folder}")
    return 1 if checks.failed else 0


if __name__ == "__main__":
    sys.exit(main())
