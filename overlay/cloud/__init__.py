"""Inert stand-in for the cloud integration.

About a dozen integrations import `homeassistant.components.cloud`. This keeps
those imports working. It never connects anywhere and is never set up:
bootstrap and the loader ignore the domain, so it never appears in
`hass.config.components` and everything that checks for it stays off.
"""

from collections.abc import Awaitable, Callable
from enum import Enum
from typing import Any

import probatio

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.typing import ConfigType

from .const import DOMAIN

__all__ = [
    "DOMAIN",
    "CloudConnectionState",
    "CloudNotAvailable",
    "CloudNotConnected",
    "async_active_subscription",
    "async_create_cloudhook",
    "async_delete_cloudhook",
    "async_get_or_create_cloudhook",
    "async_is_connected",
    "async_is_logged_in",
    "async_listen_cloudhook_change",
    "async_listen_connection_change",
    "async_remote_ui_url",
    "async_remote_ui_urls",
]

# A `cloud:` block in an existing configuration.yaml passes the config check
CONFIG_SCHEMA = probatio.Schema(
    {probatio.Optional(DOMAIN): object}, extra=probatio.ALLOW_EXTRA
)


class CloudNotAvailable(HomeAssistantError):
    """Raised when an action requires the cloud but it's not available."""


class CloudNotConnected(CloudNotAvailable):
    """Raised when an action requires the cloud but it's not connected."""


class CloudConnectionState(Enum):
    """Cloud connection state."""

    CLOUD_CONNECTED = "cloud_connected"
    CLOUD_DISCONNECTED = "cloud_disconnected"


@callback
def async_is_logged_in(hass: HomeAssistant) -> bool:
    """Never logged in."""
    return False


@callback
def async_is_connected(hass: HomeAssistant) -> bool:
    """Never connected."""
    return False


@callback
def async_active_subscription(hass: HomeAssistant) -> bool:
    """Never subscribed."""
    return False


@callback
def async_listen_connection_change(
    hass: HomeAssistant,
    target: Callable[[CloudConnectionState], Awaitable[None] | None],
) -> Callable[[], None]:
    """The state never changes."""
    return lambda: None


@callback
def async_listen_cloudhook_change(
    hass: HomeAssistant,
    webhook_id: str,
    on_change: Callable[[dict[str, Any] | None], None],
) -> Callable[[], None]:
    """There are no cloudhooks."""
    return lambda: None


async def async_get_or_create_cloudhook(hass: HomeAssistant, webhook_id: str) -> str:
    """Not available."""
    raise CloudNotConnected


async def async_create_cloudhook(hass: HomeAssistant, webhook_id: str) -> str:
    """Not available."""
    raise CloudNotConnected


async def async_delete_cloudhook(hass: HomeAssistant, webhook_id: str) -> None:
    """Do nothing, so existing entries can always be removed."""


@callback
def async_remote_ui_url(hass: HomeAssistant) -> str:
    """Not available."""
    raise CloudNotAvailable


@callback
def async_remote_ui_urls(hass: HomeAssistant) -> list[str]:
    """Not available."""
    raise CloudNotAvailable


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Refuse, so the domain can never count as loaded."""
    return False
