"""The throwaway fix and integration work in the finished image."""

import importlib.metadata

from homeassistant import loader
from homeassistant.components.sun import const
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers.translation import async_get_translations


def test_code() -> None:
    """The code of the fix is there."""
    assert const.THROWAWAY


def test_libraries() -> None:
    """Core would download these at every start."""
    assert importlib.metadata.version("feedparser") == "6.0.11"
    assert importlib.metadata.version("pyjokes") == "0.8.3"


async def test_text(start) -> None:
    """Users see the new text with our name. Dutch has no translation of it yet."""
    hass = await start()
    for language in ("en", "nl"):
        texts = await async_get_translations(hass, language, "config", ["sun"])
        text = texts["component.sun.config.step.user.description"]
        assert text == "Throwaway text of Power Pilot"


async def test_own_integration(start) -> None:
    """It is in "Add integration", with its name and texts, and can be added."""
    hass = await start()
    integrations = (await loader.async_get_integration_descriptions(hass))["core"]
    assert integrations["integration"]["throwaway"] == {
        "name": "Throwaway of Power Pilot",
        "integration_type": "service",
        "config_flow": True,
        "iot_class": "calculated",
    }
    assert "throwaway" in await loader.async_get_config_flows(hass)
    # The window asks for the texts of all integrations that can be added
    texts = await async_get_translations(hass, "nl", "config", config_flow=True)
    text = texts["component.throwaway.config.step.user.description"]
    assert text == "Toevoegen?"

    flows = hass.config_entries.flow
    form = await flows.async_init("throwaway", context={"source": "user"})
    assert form["type"] == "form"
    result = await flows.async_configure(form["flow_id"], {})
    await hass.async_block_till_done()
    assert result["result"].state is ConfigEntryState.LOADED
