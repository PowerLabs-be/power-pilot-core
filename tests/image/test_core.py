"""Cases the boot test does not cover, run inside the finished image."""

from importlib import import_module
import json
from pathlib import Path
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiohasupervisor.exceptions import SupervisorBadRequestError
import aiohttp
import pytest

from homeassistant.components import cloud
from homeassistant.components.power_pilot import account_link, migration
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import (
    HomeAssistantError,
    OAuth2TokenRequestConnectionError,
    OAuth2TokenRequestReauthError,
    UnknownImplementationError,
)
from homeassistant.helpers import config_entry_oauth2_flow as oauth2
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

OVERLAY = Path("/overlay")
TOKEN = {"access_token": "old", "refresh_token": "r", "expires_at": 0}


def add_linked_entry(hass: HomeAssistant, domain: str, title: str) -> ConfigEntry:
    """Add a linked account without setting it up."""
    entry = ConfigEntry(
        data={"auth_implementation": "cloud", "token": TOKEN},
        discovery_keys={},
        domain=domain,
        minor_version=1,
        options={},
        source="user",
        subentries_data=None,
        title=title,
        unique_id=None,
        version=1,
    )
    hass.config_entries._entries[entry.entry_id] = entry
    return entry


def test_our_integrations_can_load() -> None:
    """Core finds each one by its folder, and has the libraries it imports."""
    folders = [path for path in OVERLAY.iterdir() if path.is_dir()]
    assert folders
    for folder in folders:
        manifest = json.loads((folder / "manifest.json").read_text())
        assert manifest["domain"] == folder.name, "folder and domain must be the same"
        for file in sorted(folder.rglob("*.py")):
            path = file.relative_to(OVERLAY).with_suffix("")
            import_module(".".join(("homeassistant.components", *path.parts)))


async def test_shim_never_loads(start) -> None:
    """The domain is not set up, not even when someone asks for it."""
    hass = await start({"cloud": {"mode": "production"}})
    assert "cloud" not in hass.config.components
    assert not await async_setup_component(hass, "cloud", {})
    assert "cloud" not in hass.config.components


async def test_custom_integration_that_depends_on_cloud(start, tmp_path: Path) -> None:
    """It loads, and still does not bring the cloud back."""
    folder = tmp_path / "custom_components/needs_cloud"
    folder.mkdir(parents=True)
    (folder / "manifest.json").write_text(
        json.dumps(
            {
                "domain": "needs_cloud",
                "name": "Needs cloud",
                "version": "1.0.0",
                "dependencies": ["cloud"],
                "codeowners": [],
                "documentation": "https://example.com",
                "requirements": [],
            }
        )
    )
    (folder / "__init__.py").write_text(
        "from homeassistant.components import cloud\n"
        "async def async_setup(hass, config):\n"
        "    return not cloud.async_is_logged_in(hass)\n"
    )
    hass = await start({"needs_cloud": {}})
    assert "needs_cloud" in hass.config.components
    assert "cloud" not in hass.config.components


async def test_shim_calls(start) -> None:
    """Everything answers that there is no cloud."""
    hass = await start()
    assert not cloud.async_active_subscription(hass)
    assert not cloud.async_is_connected(hass)
    for create in (cloud.async_create_cloudhook, cloud.async_get_or_create_cloudhook):
        with pytest.raises(cloud.CloudNotConnected):
            await create(hass, "id")
    with pytest.raises(cloud.CloudNotAvailable):
        cloud.async_remote_ui_url(hass)
    await cloud.async_delete_cloudhook(hass, "id")
    cloud.async_listen_connection_change(hass, lambda _: None)()


async def test_link_is_only_for_its_own_entries(start) -> None:
    """A link refreshes its entry, and no sign-in flow can use it."""
    hass = await start()
    entry = add_linked_entry(hass, "spotify", "Listener")
    implementation = await oauth2.async_get_config_entry_implementation(hass, entry)
    assert isinstance(implementation, account_link.ExistingLinkImplementation)
    assert await oauth2.async_get_implementations(hass, "spotify") == {}
    assert await account_link._async_provide_implementation(hass, "netatmo") == []


async def test_links_can_be_switched_off(start) -> None:
    """Without the provider the entry asks to sign in, and explains why."""
    with patch.object(account_link, "KEEP_EXISTING_ACCOUNT_LINKS", False):
        hass = await start()
    entry = add_linked_entry(hass, "spotify", "Listener")
    with pytest.raises(UnknownImplementationError):
        await oauth2.async_get_config_entry_implementation(hass, entry)
    flow = SimpleNamespace(context={"entry_id": entry.entry_id})
    reason = await account_link.async_get_abort_reason(hass, flow, "spotify")
    assert reason == "account_link_ended"


@pytest.mark.parametrize("domain", ["august", "watts", "yale"])
async def test_link_only_integrations(start, domain: str) -> None:
    """These have no other way to sign in."""
    hass = await start()
    flow = SimpleNamespace(context={})
    reason = await account_link.async_get_abort_reason(hass, flow, domain)
    assert reason == "account_link_only"
    assert await account_link.async_get_abort_reason(hass, flow, "spotify") is None


async def test_refresh_errors(start) -> None:
    """A server that is down is retried, a refused token needs a sign-in."""
    hass = await start()
    link = account_link.ExistingLinkImplementation(hass, "spotify")
    with patch.object(account_link, "async_get_clientsession") as session:
        session.return_value.post = AsyncMock(side_effect=TimeoutError)
        with pytest.raises(OAuth2TokenRequestConnectionError):
            await link.async_refresh_token(TOKEN)

        response = SimpleNamespace(
            raise_for_status=lambda: (_ for _ in ()).throw(
                aiohttp.ClientResponseError(
                    SimpleNamespace(real_url="x"), (), status=400
                )
            )
        )
        session.return_value.post = AsyncMock(return_value=response)
        with pytest.raises(OAuth2TokenRequestReauthError):
            await link.async_refresh_token(TOKEN)

        response = SimpleNamespace(
            raise_for_status=lambda: None,
            json=AsyncMock(return_value={"access_token": "new", "expires_in": "60"}),
        )
        session.return_value.post = AsyncMock(return_value=response)
        token = await link.async_refresh_token(TOKEN)
    assert token["access_token"] == "new"
    assert token["refresh_token"] == "r"
    assert token["expires_at"] > time.time()


def backup_storage(*agents: str) -> dict:
    """Return the stored settings of automatic backups."""
    config = {
        "agents": {"cloud.cloud": {"protected": True, "retention": None}},
        "automatic_backups_configured": True,
        "create_backup": {
            "agent_ids": list(agents),
            "include_addons": None,
            "include_all_addons": False,
            "include_database": True,
            "include_folders": None,
            "name": None,
            "password": "x",
        },
        "last_attempted_automatic_backup": None,
        "last_completed_automatic_backup": None,
        "retention": {"copies": 3, "days": None},
        "schedule": {"days": [], "recurrence": "never", "state": "never", "time": None},
    }
    return {"backup": (1, 7, {"backups": [], "config": config})}


@pytest.mark.parametrize(
    ("agents", "result", "issue"),
    [
        (["cloud.cloud"], ["backup.local"], "backup_moved_to_device"),
        (["cloud.cloud", "nas.x"], ["nas.x"], "backup_location_removed"),
        (["backup.local"], ["backup.local"], None),
    ],
)
async def test_backup_agents(start, agents, result, issue) -> None:
    """Other locations stay, and the notice fits the change."""
    hass = await start(storage=backup_storage(*agents))
    from homeassistant.components.backup import async_get_manager

    config = async_get_manager(hass).config.data
    assert config.create_backup.agent_ids == result
    assert "cloud.cloud" not in config.agents
    issues = {
        issue_id
        for domain, issue_id in ir.async_get(hass).issues
        if domain in ("backup", "power_pilot") and "nas.x" not in issue_id
    }
    assert issues == ({issue} if issue else set())


@pytest.mark.parametrize(
    ("version", "installed", "offered", "restored"),
    [
        ("2026.12.3", "2026.12.4", "2026.12.4", True),
        ("2026.12.4", "2026.12.4", "2026.12.4", True),
        ("2026.12.4", "2026.12.4.1", "2026.12.4.1", True),
        # The Supervisor can install what we offer
        ("2026.12.4", "2026.12.3", "2026.12.4", True),
        ("2026.12.4.1", "2026.12.4", "2026.12.4.1", True),
        # Home Assistant is ahead of us, or we skipped that version
        ("2026.12.5", "2026.12.4", "2026.12.4", False),
        ("2027.1.0b1", "2026.12.4.1", "2026.12.4.1", False),
        ("2026.12.4", "2026.12.3", "2026.12.5", False),
        # Nothing is known about newer versions
        ("2026.12.5", "2026.12.4", None, False),
        (None, "2026.12.4", "2026.12.4", True),
    ],
)
async def test_backup_of_a_newer_version(
    version: str | None, installed: str, offered: str | None, restored: bool
) -> None:
    """It is refused before anything is touched, any other one is restored."""
    from homeassistant.components.hassio import backup

    info = SimpleNamespace(version=installed, version_latest=offered)
    # The restore itself is not part of this test, it ends at the Supervisor
    supervisor = AsyncMock(side_effect=SupervisorBadRequestError("asked to restore"))
    writer = object.__new__(backup.SupervisorBackupReaderWriter)
    writer._hass = None
    writer._client = SimpleNamespace(
        homeassistant=SimpleNamespace(info=AsyncMock(return_value=info)),
        backups=SimpleNamespace(partial_restore=supervisor),
    )
    found = SimpleNamespace(homeassistant_version=version, database_included=True)
    agent = SimpleNamespace(
        domain="hassio", location=None, async_get_backup=AsyncMock(return_value=found)
    )
    manager = SimpleNamespace(backup_agents={"hassio.local": agent})

    async def restore(homeassistant: bool) -> str:
        supervisor.reset_mock()
        with (
            patch.object(backup, "async_get_backup_manager", return_value=manager),
            pytest.raises(HomeAssistantError) as error,
        ):
            await writer.async_restore_backup(
                "abc",
                agent_id="hassio.local",
                on_progress=lambda event: None,
                open_stream=None,
                password=None,
                restore_addons=["core_mosquitto"],
                restore_database=homeassistant,
                restore_folders=None,
                restore_homeassistant=homeassistant,
            )
        return str(error.value)

    message = await restore(homeassistant=True)
    assert (message == "asked to restore") is restored
    assert supervisor.called is restored
    if not restored:
        assert version in message
        assert installed in message
    # Only an app or a folder can come from any version
    assert await restore(homeassistant=False) == "asked to restore"


async def test_voice_satellites_keep_their_assistant(start, tmp_path: Path) -> None:
    """They remember it by name, so every new name is there only once."""
    # This one is switched off during the start
    late_state = {
        "entity_id": "select.late",
        "state": "Home Assistant Cloud 1",
        "attributes": {"options": ["preferred", "Home Assistant Cloud 1"]},
    }
    last_seen = dt_util.utcnow().isoformat()
    stored = [{"state": late_state, "extra_data": None, "last_seen": last_seen}]
    hass = await start(
        {"assist_pipeline": {}, "select": {}},
        storage={"core.restore_state": (1, 1, stored)},
    )
    from homeassistant.components import assist_pipeline

    (default,) = assist_pipeline.async_get_pipelines(hass)
    await assist_pipeline.async_update_pipeline(hass, default, name="Home Assistant")
    data = default.to_json()
    data.pop("id")
    store = hass.data[assist_pipeline.pipeline.KEY_ASSIST_PIPELINE].pipeline_store
    stt = {"stt_engine": "cloud", "stt_language": "nl"}
    tts = {"tts_engine": "cloud", "tts_language": "nl"}
    ids = {"default": default.id}
    for key, name, engines in (
        ("cloud", "Home Assistant Cloud", stt),
        ("cloud 1", "Home Assistant Cloud 1", {}),
        ("own", "Power Pilot 1", {}),
        ("same name", "Home Assistant Cloud", tts),
    ):
        item = await store.async_create_item({**data, "name": name, **engines})
        ids[key] = item.id

    async def connect(name: str) -> assist_pipeline.AssistPipelineSelect:
        select = assist_pipeline.AssistPipelineSelect(hass, "select", name)
        select.entity_id = f"select.{name}"
        await hass.data["entity_components"]["select"].async_add_entities([select])
        return select

    chosen = {
        "kitchen": "Home Assistant Cloud",
        "living": "Home Assistant Cloud 1",
        "office": "Home Assistant",
        "hall": "preferred",
        "offline": "Home Assistant Cloud 1",
    }
    for name, option in chosen.items():
        satellite = await connect(name)
        await satellite.async_select_option(option)
    satellite._attr_available = False
    satellite.async_write_ha_state()

    await migration.async_migrate(hass)
    names = {pipeline.id: pipeline.name for pipeline in store.async_items()}
    assert {key: names[pipeline_id] for key, pipeline_id in ids.items()} == {
        "default": "Home Assistant",
        "cloud": "Power Pilot",
        "cloud 1": "Power Pilot 2",
        "own": "Power Pilot 1",
        "same name": "Power Pilot 3",
    }
    saved = json.loads((tmp_path / ".storage/core.restore_state").read_text())["data"]
    states = {item["state"]["entity_id"]: item["state"]["state"] for item in saved}
    assert states["select.living"] == states["select.late"] == "Power Pilot 2"

    satellite._attr_available = True
    satellite.async_write_ha_state()
    await connect("late")
    assert {
        name: assist_pipeline.select.get_chosen_pipeline(hass, "select", name)
        for name in (*chosen, "late")
    } == {
        "kitchen": ids["cloud"],
        "living": ids["cloud 1"],
        "office": ids["default"],
        "hall": None,
        "offline": ids["cloud 1"],
        "late": ids["cloud 1"],
    }

    issue = ir.async_get(hass).async_get_issue(
        "power_pilot", "voice_assistants_without_speech"
    )
    assert issue.translation_placeholders["assistants"] == "Power Pilot, Power Pilot 3"


async def test_a_failing_step_does_not_stop_the_others(start, caplog) -> None:
    """The clean-up goes on and the start does not fail."""
    hass = await start()
    broken = AsyncMock(side_effect=ValueError)
    remove = AsyncMock()
    with (
        patch.object(migration, "_async_migrate_backups", broken),
        patch.object(migration, "_async_remove_cloud", remove),
    ):
        await migration.async_migrate(hass)
    remove.assert_awaited_once()
    assert "Clean-up step" in caplog.text


async def test_network_storage_action_finds_its_devices() -> None:
    """The action selects devices by a model that we renamed."""
    from homeassistant.components import hassio
    from homeassistant.components.hassio.const import SupervisorEntityModel
    from homeassistant.util.yaml import load_yaml

    services = load_yaml(str(Path(hassio.__file__).parent / "services.yaml"))
    text = json.dumps(services["mount_reload"])
    assert f'"model": "{SupervisorEntityModel.MOUNT}"' in text


@pytest.mark.parametrize(
    ("entity", "version", "page"),
    [
        (
            "Core",
            "2026.12.4",
            "PowerLabs-be/power-pilot-core/releases/tag/pp-2026.12.4",
        ),
        ("Supervisor", "2026.12.4", "home-assistant/supervisor/releases/tag/2026.12.4"),
        ("Supervisor", "2026.12.5.dev1601", "home-assistant/supervisor/commits/main"),
        *(
            (
                "Supervisor",
                version,
                f"PowerLabs-be/power-pilot-supervisor/releases/tag/{version}",
            )
            for version in ("2026.12.5.1", "2026.12.5.dev160101")
        ),
    ],
)
def test_release_notes(entity: str, version: str, page: str) -> None:
    """The link goes to the one who published that version."""
    from homeassistant.components.hassio import update

    url = getattr(update, f"Supervisor{entity}UpdateEntity").release_url
    offered = SimpleNamespace(latest_version=version)
    assert url.fget(offered) == f"https://github.com/{page}"


async def test_analytics_are_never_sent(start) -> None:
    """Also not when an existing installation agreed to it."""
    hass = await start(
        storage={
            "core.analytics": (
                1,
                1,
                {
                    "onboarded": True,
                    "preferences": {"base": True, "usage": True, "snapshots": True},
                    "uuid": "x",
                },
            )
        }
    )
    from homeassistant.components.analytics import DATA_COMPONENT

    analytics = hass.data[DATA_COMPONENT]
    assert analytics.preferences["base"]
    with patch.object(analytics, "_session", create=True) as session:
        await analytics.async_schedule()
        await analytics.send_analytics()
        await analytics.send_snapshot()
    session.post.assert_not_called()
    assert analytics._basic_scheduled is None
    assert analytics._snapshot_scheduled is None
