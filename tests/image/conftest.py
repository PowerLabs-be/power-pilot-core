"""A real Core per test, with the settings and stored data the test asks for."""

from collections.abc import AsyncGenerator, Awaitable, Callable
import json
from pathlib import Path
from typing import Any

import pytest_asyncio

from homeassistant import bootstrap, loader
from homeassistant.config_entries import ConfigEntries
from homeassistant.core import HomeAssistant

type StartCore = Callable[..., Awaitable[HomeAssistant]]


@pytest_asyncio.fixture
async def start(tmp_path: Path) -> AsyncGenerator[StartCore]:
    """Return a function that starts Core like bootstrap does."""
    running: list[HomeAssistant] = []

    async def start_core(
        config: dict | None = None, storage: dict[str, Any] | None = None
    ) -> HomeAssistant:
        folder = tmp_path / ".storage"
        folder.mkdir()
        for key, (version, minor, data) in (storage or {}).items():
            (folder / key).write_text(
                json.dumps(
                    {
                        "version": version,
                        "minor_version": minor,
                        "key": key,
                        "data": data,
                    }
                )
            )
        hass = HomeAssistant(str(tmp_path))
        loader.async_setup(hass)
        hass.config_entries = ConfigEntries(hass, {})
        await bootstrap.async_load_base_functionality(hass)
        assert await bootstrap.async_from_config_dict(
            {"homeassistant": {}, "http": {"server_port": 18123}, **(config or {})},
            hass,
        )
        running.append(hass)
        await hass.async_start()
        await hass.async_block_till_done()
        return hass

    yield start_core
    for hass in running:
        await hass.async_stop(force=True)
