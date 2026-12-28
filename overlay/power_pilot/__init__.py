"""Power Pilot: takes over an existing Home Assistant installation."""

from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.typing import ConfigType

from . import account_link
from .const import DOMAIN
from .migration import async_migrate, async_rename_linked_entries

CONFIG_SCHEMA = cv.empty_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up Power Pilot."""
    account_link.async_setup(hass)
    # Before those integrations start, they use the title in messages
    await async_rename_linked_entries(hass)
    async_at_started(hass, async_migrate)
    return True
