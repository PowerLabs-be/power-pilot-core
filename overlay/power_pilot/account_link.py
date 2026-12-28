"""Existing account links: keep refreshing them, never make new ones.

Some integrations can sign in through an online account linking service. The
refresh request of such a link only carries the refresh token, so links made
before the move to Power Pilot keep working without any account.
"""

import asyncio
from typing import Any, override

from homeassistant import data_entry_flow
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import OAuth2TokenRequestConnectionError
from homeassistant.helpers import config_entry_oauth2_flow as oauth2
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.loader import async_get_integration

from .const import ACCOUNT_LINK_URL, CLOUD_DOMAIN, KEEP_EXISTING_ACCOUNT_LINKS

_TIMEOUT = 30


class ExistingLinkImplementation(oauth2.AbstractOAuth2Implementation):
    """Refreshes tokens, and nothing else."""

    # Checked by async_get_implementations, which is what sign-in flows use
    refresh_only = True

    def __init__(self, hass: HomeAssistant, service: str) -> None:
        """Initialize."""
        self.hass = hass
        self.service = service

    @property
    @override
    def name(self) -> str:
        """Name of the implementation."""
        return "Existing link"

    @property
    @override
    def domain(self) -> str:
        """Domain stored in the config entries that use it."""
        return CLOUD_DOMAIN

    @property
    @override
    def service_domain(self) -> str:
        """Domain of the service the tokens are for."""
        return self.service

    @override
    async def async_generate_authorize_url(self, flow_id: str) -> str:
        """Never reached: sign-in flows do not get this implementation."""
        raise NotImplementedError

    @override
    async def async_resolve_external_data(self, external_data: Any) -> dict:
        """Never reached: sign-in flows do not get this implementation."""
        raise NotImplementedError

    @override
    async def _async_refresh_token(self, token: dict) -> dict:
        """Refresh a token. The base class maps the client errors."""
        try:
            async with asyncio.timeout(_TIMEOUT):
                response = await async_get_clientsession(self.hass).post(
                    f"{ACCOUNT_LINK_URL}/refresh_token/{self.service}",
                    json={"refresh_token": token["refresh_token"]},
                )
                response.raise_for_status()
                new_token = await response.json()
        except TimeoutError as err:
            raise OAuth2TokenRequestConnectionError(domain=self.service) from err
        return {**token, **new_token, "service": self.service}


async def _async_provide_implementation(
    hass: HomeAssistant, domain: str
) -> list[oauth2.AbstractOAuth2Implementation]:
    """Provide it only to integrations that have an existing link."""
    if any(
        entry.data.get("auth_implementation") == CLOUD_DOMAIN
        for entry in hass.config_entries.async_entries(domain)
    ):
        return [ExistingLinkImplementation(hass, domain)]
    return []


@callback
def async_setup(hass: HomeAssistant) -> None:
    """Register the provider."""
    if KEEP_EXISTING_ACCOUNT_LINKS:
        oauth2.async_add_implementation_provider(
            hass, CLOUD_DOMAIN, _async_provide_implementation
        )


async def async_get_abort_reason(
    hass: HomeAssistant, flow: data_entry_flow.FlowHandler, domain: str
) -> str | None:
    """Explain why a sign-in is not possible, called when nothing can be offered.

    Returns a key below `config.abort` in our translations, or None to keep the
    normal behavior.
    """
    # Depending on the service means there is no other normal way to sign in. The
    # raw manifest still says so, the loader hides it everywhere else.
    manifest = (await async_get_integration(hass, domain)).manifest
    if CLOUD_DOMAIN in manifest.get("dependencies", []):
        return "account_link_only"

    entry = hass.config_entries.async_get_entry(flow.context.get("entry_id", ""))
    if entry and entry.data.get("auth_implementation") == CLOUD_DOMAIN:
        return "account_link_ended"
    return None
