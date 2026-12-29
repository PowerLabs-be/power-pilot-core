"""Keep the data of a newer version away from an older Core."""

from aiohasupervisor import SupervisorClient
from awesomeversion import AwesomeVersion

from homeassistant.exceptions import HomeAssistantError


async def async_check_version(client: SupervisorClient, version: str | None) -> None:
    """Refuse a backup that is newer than the Core on this device.

    The Supervisor installs the version that is in the backup. When it can't, it
    goes on with the Core that is there. Of Home Assistant every version exists,
    but we may not have the newest one yet. Then an older Core would start on data
    that it can't read, without history and energy, and nobody would be told.
    """
    core = await client.homeassistant.info()
    # The version that is offered is always there, so the Supervisor can install it
    if not version or not core.version or version == core.version_latest:
        return
    if AwesomeVersion(version) <= AwesomeVersion(core.version):
        return
    raise HomeAssistantError(
        f"This backup was made with version {version}. That is newer than version "
        f"{core.version} on this device, which can't read it. Update Power Pilot Core "
        f"first. If there is no update yet, wait until there is one to {version} or "
        "newer. Nothing was changed."
    )
