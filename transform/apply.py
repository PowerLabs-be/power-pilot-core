"""Turn an official Home Assistant Core tree into Power Pilot Core.

usage: apply.py <tree> <pins.json> <version>

Runs inside the image build, on the installed tree. Every edit names the exact
text it replaces and how often it occurs. When Home Assistant changes that
text, the build stops here and says which edit needs attention.
"""

import ast
import json
from pathlib import Path
import shutil
import sys

sys.path.insert(0, str(Path(__file__).parent))

import fixes
import names

# Other parts of an integration that Core reads from homeassistant/generated
GENERATED = {
    "application_credentials",
    "bluetooth",
    "dhcp",
    "homekit",
    "lorawan",
    "mqtt",
    "ssdp",
    "usb",
    "zeroconf",
}


class AnchorError(Exception):
    """An edit no longer matches the upstream source."""


class Tree:
    """The `homeassistant` package that is edited in place."""

    def __init__(self, root: Path) -> None:
        """Initialize."""
        self.package = root / "homeassistant"

    def sub(self, file: str, old: str, new: str, count: int = 1) -> None:
        """Replace an exact text that must occur exactly `count` times."""
        path = self.package / file
        text = path.read_text(encoding="utf-8")
        if (found := text.count(old)) != count:
            raise AnchorError(f"{file}: expected {count}x, found {found}x:\n{old}")
        path.write_text(text.replace(old, new), encoding="utf-8")

    def after(self, file: str, anchor: str, new: str) -> None:
        """Insert a text after an anchor that must occur exactly once."""
        self.sub(file, anchor, anchor + new)

    def drop_keys(self, file: str, *keys: str) -> None:
        """Remove keys from the only dictionary of a generated file."""
        path = self.package / file
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        (table,) = (
            node.value
            for node in ast.parse("".join(lines)).body
            if isinstance(node, ast.Assign)
        )
        found = {
            key.value: (key.lineno - 1, value.end_lineno)
            for key, value in zip(table.keys, table.values, strict=True)
        }
        for key in sorted(keys, reverse=True):
            if key not in found:
                raise AnchorError(f"{file}: no key {key}")
            start, end = found[key]
            del lines[start:end]
        path.write_text("".join(lines), encoding="utf-8")


def apply_overlay(tree: Tree) -> None:
    """Replace the cloud integration by the shim and add our integration."""
    components = tree.package / "components"
    shutil.rmtree(components / "cloud")
    for source in fixes.OVERLAYS:
        shutil.copytree(
            source,
            components / source.name,
            ignore=shutil.ignore_patterns("__pycache__"),
        )


def offer_integrations(tree: Tree) -> None:
    """Show our own integrations in "Add integration".

    Core reads those from files that Home Assistant generates from its source.
    """
    file = tree.package / "generated/integrations.json"
    data = json.loads(file.read_text("utf-8"))
    for source in fixes.OVERLAYS:
        manifest = json.loads((source / "manifest.json").read_text("utf-8"))
        if not manifest.get("config_flow"):
            continue
        domain = manifest["domain"]
        files = {file.stem for file in source.glob("application_credentials.py")}
        if missing := GENERATED & (manifest.keys() | files):
            raise AnchorError(
                f"overlay/{domain}: {', '.join(sorted(missing))} has no "
                "effect yet, add it to homeassistant/generated with an edit in apply.py"
            )
        # The source of Home Assistant has strings.json, the image does not use it
        for texts in sorted(source.glob("translations/*.json")):
            if "[%key:" in texts.read_text("utf-8"):
                raise AnchorError(
                    f"overlay/{domain}: write out the [%key:...%] in {texts.name}"
                )
        kind = (
            "helper" if manifest.get("integration_type") == "helper" else "integration"
        )
        tree.after(
            "generated/config_flows.py", f'    "{kind}": [\n', f'        "{domain}",\n'
        )
        data[kind][domain] = {"integration_type": "hub"} | {
            key: manifest[key]
            for key in (
                "name",
                "integration_type",
                "categories",
                "connectivity",
                "config_flow",
                "iot_class",
                "single_config_entry",
            )
            if key in manifest
        }
    file.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def remove_cloud(tree: Tree) -> None:
    """Never load the cloud domain, whatever asks for it."""
    # A leftover config entry, a `cloud:` block and recovery mode all end up here
    tree.sub(
        "bootstrap.py",
        "    return domains\n\n\nasync def _async_resolve_domains_and_preload(",
        "    # Power Pilot: not part of this product, also not for existing\n"
        "    # installations that still have a config entry or a YAML block\n"
        '    domains.discard("cloud")\n'
        "\n"
        "    return domains\n\n\nasync def _async_resolve_domains_and_preload(",
    )
    # A dependency, also one of a custom integration
    tree.sub(
        "loader.py",
        '        return self.manifest.get("dependencies", [])\n',
        "        # Power Pilot: the cloud integration is an inert shim, see\n"
        "        # components/cloud. Importing it is enough, never set it up.\n"
        '        dependencies = self.manifest.get("dependencies", [])\n'
        '        if "cloud" in dependencies:\n'
        '            return [domain for domain in dependencies if domain != "cloud"]\n'
        "        return dependencies\n",
    )
    tree.sub(
        "bootstrap.py",
        '    # To provide account link implementations\n    "cloud",\n',
        '    # To provide account link implementations\n    "power_pilot",\n',
    )
    tree.sub(
        "bootstrap.py",
        '    "network",\n    "system_health",\n',
        '    "network",\n    "power_pilot",\n    "system_health",\n',
    )
    # Texts in Python code that name the service
    tree.sub(
        "components/cast/services.py",
        'HTTPS. Enable Home"\n    " Assistant Cloud or set up an external URL',
        'HTTPS."\n    " Set up an external URL',
    )
    tree.sub(
        "components/loqed/__init__.py",
        '"Unable to create Home Assistant Cloud webhook"',
        '"Unable to create webhook"',
    )
    tree.sub(
        "components/assist_pipeline/default_pipeline.py",
        'message="Home Assistant Cloud authentication failed"',
        'message="Authentication failed"',
    )
    tree.sub(
        "auth/providers/trusted_networks.py",
        '"Can\'t allow access from Home Assistant Cloud"',
        '"Can\'t allow access from a cloud connection"',
    )
    tree.sub(
        "components/config/llm.py",
        '        "finds itself: the local network address, and the Home Assistant Cloud "\n'
        '        "address. The',
        '        "finds itself, such as the local network address. The',
    )


def keep_account_links(tree: Tree) -> None:
    """Let existing links refresh, but never offer them for a sign-in."""
    file = "helpers/config_entry_oauth2_flow.py"
    tree.sub(
        file,
        "        raise ImplementationUnavailableError(*exceptions)\n\n    return registered\n",
        "        raise ImplementationUnavailableError(*exceptions)\n\n"
        "    # Power Pilot: sign-in flows call this. Existing account links can only\n"
        "    # refresh, see components/power_pilot/account_link.py\n"
        "    return {\n"
        "        key: implementation\n"
        "        for key, implementation in registered.items()\n"
        '        if not getattr(implementation, "refresh_only", False)\n'
        "    }\n",
    )
    tree.after(
        file,
        "        if not implementations:\n",
        "            # Power Pilot: explain it when the account was linked before\n"
        "            from homeassistant.components.power_pilot import (  # noqa: PLC0415\n"
        "                account_link,\n"
        "            )\n"
        "\n"
        "            if reason := await account_link.async_get_abort_reason(\n"
        "                self.hass, self, self.DOMAIN\n"
        "            ):\n"
        '                return self.async_abort(reason=reason, translation_domain="power_pilot")\n',
    )


def stop_analytics(tree: Tree) -> None:
    """Never send analytics, whatever an existing installation chose."""
    file = "components/analytics/analytics.py"
    for signature, docstring in (
        (
            "async def send_analytics(self, _: datetime | None = None)",
            "Send analytics.",
        ),
        (
            "async def send_snapshot(self, _: datetime | None = None)",
            "Send a snapshot.",
        ),
        ("async def async_schedule(self)", "Schedule analytics."),
    ):
        tree.after(
            file,
            f'    {signature} -> None:\n        """{docstring}"""\n',
            "        return  # Power Pilot never sends analytics\n\n",
        )
    # Previews of services that are not part of this product
    tree.drop_keys("generated/labs.py", "analytics", "cloud")


def adapt_supervisor(tree: Tree) -> None:
    """Fit the Supervisor integration to our images and version file."""
    # Our own version file and Core image make the official Supervisor report the
    # system as unsupported. That is by design here. Other reasons are still shown.
    tree.sub(
        "components/hassio/coordinator.py",
        'UNSUPPORTED_SKIP_REPAIR = {"privileged"}\n',
        "\n"
        "# Power Pilot: true by design, because we have our own version file and image\n"
        "UNSUPPORTED_BY_DESIGN = {\n"
        '    "custom_update_source",\n'
        '    "home_assistant_core_custom_image",\n'
        "}\n"
        'UNSUPPORTED_SKIP_REPAIR = {"privileged"} | UNSUPPORTED_BY_DESIGN\n',
    )
    file = "components/hassio/system_health.py"
    tree.sub(
        file,
        "from .coordinator import (\n    get_addons_list,\n    get_host_info,\n    get_info,\n",
        "from .coordinator import (\n    UNSUPPORTED_BY_DESIGN,\n    get_addons_list,\n"
        "    get_host_info,\n    get_info,\n    get_issues_info,\n",
    )
    tree.sub(
        file,
        '    if supervisor_info and supervisor_info.get("supported"):\n',
        "    issues = get_issues_info(hass)\n"
        "    reasons = issues.unsupported_reasons if issues else set()\n"
        "    if supervisor_info and (\n"
        '        supervisor_info.get("supported")\n'
        "        or (reasons and reasons <= UNSUPPORTED_BY_DESIGN)\n"
        "    ):\n",
    )
    tree.sub(
        file,
        "        f\"https://version.home-assistant.io/{info.get('channel')}.json\",\n",
        "        f\"{VERSION_URL}/{info.get('channel')}.json\",\n",
    )
    tree.after(
        file,
        "from homeassistant.components import system_health\n",
        "from homeassistant.components.power_pilot.const import VERSION_URL\n",
    )
    # Errors of the Supervisor, shown as they are in the interface
    file = "components/hassio/websocket_api.py"
    tree.sub(file, "message=str(err)\n", "message=brand_external(str(err))\n", 4)
    tree.after(
        file,
        "from homeassistant.components import websocket_api\n",
        "from homeassistant.components.power_pilot.name_rule import brand_external\n",
    )
    # Do not restore a backup of a version that we do not have yet
    file = "components/hassio/backup.py"
    tree.after(
        file,
        "        backup = await manager.backup_agents[agent_id].async_get_backup(backup_id)\n",
        "        if restore_homeassistant:\n"
        "            await async_check_version(self._client, backup.homeassistant_version)\n",
    )
    tree.sub(
        file,
        "from homeassistant.const import __version__ as HAVERSION\n",
        "from homeassistant.components.power_pilot.restore import async_check_version\n"
        "from homeassistant.const import __version__ as HAVERSION\n",
    )
    # Release notes of the updates we publish
    file = "components/hassio/update.py"
    tree.sub(
        file,
        '        subdomain = "rc" if version.beta else "www"\n'
        '        return f"https://{subdomain}.home-assistant.io/latest-release-notes/"\n',
        "        return (\n"
        '            f"https://github.com/PowerLabs-be/power-pilot-core/releases/tag/pp-{version}"\n'
        "        )\n",
    )
    tree.sub(
        file,
        'f"https://github.com/home-assistant/operating-system/releases/tag/{version}"',
        'f"https://github.com/PowerLabs-be/power-pilot-operating-system/releases/tag/{version}"',
    )
    official = (
        "        if version.dev or version.strategy == AwesomeVersionStrategy.UNKNOWN:\n"
        '            return "https://github.com/home-assistant/supervisor/commits/main"\n'
    )
    tree.sub(
        file,
        official,
        "        # Power Pilot: our own Supervisor has one number more than the official\n"
        "        # one it is based on, 2026.12.5.1 or 2026.12.5.dev160101\n"
        '        if re.fullmatch(r"\\d+\\.\\d+\\.\\d+\\.(\\d+|dev\\d{6,})", version):\n'
        "            return (\n"
        '                "https://github.com/PowerLabs-be/power-pilot-supervisor"\n'
        '                f"/releases/tag/{version}"\n'
        "            )\n" + official,
    )
    # Blueprints and cards use IDs such as update.home_assistant_core_update.
    # Keep them on new installations, although the devices have another name.
    tree.sub(
        "helpers/entity_registry.py",
        "            parts=parts,\n        )\n        return self.async_get_available_entity_id(\n",
        "            parts=parts,\n        )\n"
        '        if platform == "hassio":  # Power Pilot: keep the well-known entity IDs\n'
        '            object_id = object_id.replace("Power Pilot", "Home Assistant")\n'
        "        return self.async_get_available_entity_id(\n",
    )


def adapt_names(tree: Tree) -> None:
    """Keep what depends on a name that changes, and brand external texts."""
    # The entity ID follows from the name and is used everywhere
    tree.sub(
        "components/conversation/default_agent.py",
        '    _attr_name = "Home Assistant"\n',
        '    entity_id = "conversation.home_assistant"\n'
        '    _attr_name = "Power Pilot"\n',
    )
    file = "components/homeassistant_alerts/__init__.py"
    tree.sub(
        file,
        '                        "title": alert_content["title"],\n'
        '                        "description": alert_content["content"],\n',
        '                        "title": brand_external(alert_content["title"]),\n'
        '                        "description": brand_external(alert_content["content"]),\n',
    )
    tree.after(
        file,
        "import logging\n\n",
        "from homeassistant.components.power_pilot.name_rule import brand_external\n",
    )
    file = "components/brands/__init__.py"
    tree.sub(
        file,
        "        # 1. Try custom integration local files\n",
        "        # 0. Power Pilot: our own images for the product itself\n"
        "        if domain in BRANDED_DOMAINS and (\n"
        "            data := await self._hass.async_add_executor_job(\n"
        "                _read_brand_file, BRAND_IMAGES, image\n"
        "            )\n"
        "        ):\n"
        "            return self._build_response(data)\n"
        "\n"
        "        # 1. Try custom integration local files\n",
    )
    tree.after(
        file,
        "from homeassistant.components.http import KEY_AUTHENTICATED, HomeAssistantView\n",
        "from homeassistant.components.power_pilot.const import (\n"
        "    BRAND_IMAGES,\n    BRANDED_DOMAINS,\n)\n",
    )


def use_own_images(tree: Tree) -> None:
    """Give browsers our images at an address of our own.

    They keep an image for a month, so after a move the installed web app and the
    push notifications would still have the logo of Home Assistant.
    """
    for file, count in (
        ("components/frontend/helpers.py", 3),
        ("components/html5/notify.py", 2),
    ):
        tree.sub(file, '"/static/i', '"/static/power-pilot/i', count)


def use_own_color(tree: Tree) -> None:
    """Show our teal in the title bar of the installed web app.

    The same as --primary-color in our frontend, where all other colors are.
    """
    tree.sub(
        "components/frontend/helpers.py",
        'DEFAULT_THEME_COLOR = "#2980b9"',
        'DEFAULT_THEME_COLOR = "#00a090"',
    )


def set_version(tree: Tree, core: str, version: str) -> None:
    """Show our rebuild number (2026.12.3.1) in the interface and the logs."""
    if version != core and not version.startswith(f"{core}."):
        raise AnchorError(f"version {version} does not belong to Core {core}")
    major, minor, patch = core.split(".", 2)
    tree.sub(
        "const.py",
        f"MAJOR_VERSION: Final = {major}\nMINOR_VERSION: Final = {minor}\n"
        f'PATCH_VERSION: Final = "{patch}"\n',
        f"MAJOR_VERSION: Final = {major}\nMINOR_VERSION: Final = {minor}\n"
        f'PATCH_VERSION: Final = "{version.split(".", 2)[2]}"\n',
    )


def main(root: str, pins: str, version: str) -> None:
    """Apply everything."""
    tree = Tree(Path(root))
    set_version(tree, json.loads(Path(pins).read_text())["core"], version)
    apply_overlay(tree)
    offer_integrations(tree)
    try:
        remove_cloud(tree)
        keep_account_links(tree)
        stop_analytics(tree)
        adapt_supervisor(tree)
        adapt_names(tree)
        use_own_images(tree)
        use_own_color(tree)
        for line in names.apply(tree.package):
            print(line)
    except (AnchorError, names.NameRuleError) as err:
        if fix := fixes.changed_by(str(err)):
            err.add_note(f"Our own fix {fix} changes this file, look there first")
        else:
            err.add_note("No fix of ours changes this file, so Home Assistant did")
        raise


if __name__ == "__main__":
    main(*sys.argv[1:])
