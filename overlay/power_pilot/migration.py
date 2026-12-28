"""Clean up what the cloud integration leaves behind in an existing installation.

Every step can run at each start: it does nothing when there is nothing left.
The files `.cloud/` and `.storage/cloud` are not touched, so going back to
Home Assistant stays possible. Nothing in Power Pilot reads them.
"""

import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.hassio import is_hassio
from homeassistant.loader import IntegrationNotFound, async_get_integration

from .const import CLOUD_BACKUP_AGENT, CLOUD_DOMAIN, DOMAIN

_LOGGER = logging.getLogger(__name__)

# Names the cloud integration gave to entries, users and voice assistants
_CLOUD_NAME = re.compile(r"Home Assistant (?:Cloud|Link)(?: \d+)?")
_PIPELINE_NAME = "Power Pilot"
# The system user for images in dashboards. Core finds it by its ID
_CONTENT_USER = ("Home Assistant Content", "Power Pilot Content")


async def async_migrate(hass: HomeAssistant) -> None:
    """Run all steps. A step that fails must not stop the others."""
    for step in (
        _async_stop_diagnostics,
        _async_migrate_backups,
        _async_migrate_voice_assistants,
        _async_migrate_ai_tasks,
        _async_remove_cloud,
        _async_rename_content_user,
    ):
        try:
            await step(hass)
        except Exception:
            _LOGGER.exception("Clean-up step %s failed", step.__name__)


async def _async_stop_diagnostics(hass: HomeAssistant) -> None:
    """Turn off the crash reports of the Supervisor to its developers."""
    if not is_hassio(hass):
        return
    from homeassistant.components import hassio

    if hassio.get_supervisor_info(hass).get("diagnostics"):
        await hassio.async_update_diagnostics(hass, False)


async def _async_migrate_backups(hass: HomeAssistant) -> None:
    """Move automatic backups from the cloud to this device and tell the user."""
    if "backup" not in hass.config.components:
        return
    from homeassistant.components.backup import async_get_manager

    manager = async_get_manager(hass)
    config = manager.config
    was_used = CLOUD_BACKUP_AGENT in config.data.create_backup.agent_ids
    if not was_used and CLOUD_BACKUP_AGENT not in config.data.agents:
        return

    config.remove_agent(CLOUD_BACKUP_AGENT)
    manager.known_backups.remove_failed_agent(CLOUD_BACKUP_AGENT)
    if not was_used:
        return

    issue = "backup_location_removed"
    if not config.data.create_backup.agent_ids:
        issue = "backup_moved_to_device"
        local_agent = "hassio.local" if is_hassio(hass) else "backup.local"
        config.update(create_backup={"agent_ids": [local_agent]})
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue,
        is_fixable=True,
        # Survives a restart, until the user confirms it
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=issue,
        translation_placeholders={"backup_settings": "/config/backup/settings"},
    )


def _cloud_entities(hass: HomeAssistant) -> set[str]:
    """Return the entities the cloud integration registered."""
    return {
        entry.entity_id
        for entry in er.async_get(hass).entities.values()
        if entry.platform == CLOUD_DOMAIN
    }


async def _async_migrate_voice_assistants(hass: HomeAssistant) -> None:
    """Take the cloud speech engines and names out of the voice assistants."""
    if "assist_pipeline" not in hass.config.components:
        return
    from homeassistant.components import assist_pipeline

    engines = {CLOUD_DOMAIN, *_cloud_entities(hass)}
    for pipeline in assist_pipeline.async_get_pipelines(hass):
        changes: dict[str, Any] = {}
        if pipeline.stt_engine in engines:
            changes |= {"stt_engine": None, "stt_language": None}
        if pipeline.tts_engine in engines:
            changes |= {"tts_engine": None, "tts_language": None, "tts_voice": None}
        if pipeline.conversation_engine in engines:
            changes["conversation_engine"] = "conversation.home_assistant"
        satellites: list[str] = []
        if _CLOUD_NAME.fullmatch(pipeline.name):
            changes["name"] = _PIPELINE_NAME
            # Voice satellites remember their assistant by name
            satellites = [
                state.entity_id
                for state in hass.states.async_all("select")
                if state.state == pipeline.name
                and "preferred" in state.attributes.get("options", ())
            ]
        if changes:
            await assist_pipeline.async_update_pipeline(hass, pipeline, **changes)
        if satellites:
            await hass.services.async_call(
                "select",
                "select_option",
                {"entity_id": satellites, "option": _PIPELINE_NAME},
                blocking=True,
            )


async def _async_migrate_ai_tasks(hass: HomeAssistant) -> None:
    """Forget cloud entities that were chosen for AI tasks."""
    if "ai_task" not in hass.config.components:
        return
    from homeassistant.components.ai_task.const import (
        DATA_PREFERENCES,
    )

    preferences = hass.data[DATA_PREFERENCES]
    entities = _cloud_entities(hass)
    if gone := {
        key: None
        for key in ("evaluate_entity_id", "gen_data_entity_id", "gen_image_entity_id")
        if getattr(preferences, key) in entities
    }:
        preferences.async_set_preferences(**gone)


async def async_rename_linked_entries(hass: HomeAssistant) -> None:
    """Rename entries that got the name of the cloud service as their title."""
    for entry in hass.config_entries.async_entries():
        if entry.domain == CLOUD_DOMAIN or not _CLOUD_NAME.fullmatch(entry.title):
            continue
        try:
            title = (await async_get_integration(hass, entry.domain)).name
        except IntegrationNotFound:  # A custom integration that was removed
            title = entry.domain
        hass.config_entries.async_update_entry(entry, title=title)


async def _async_remove_cloud(hass: HomeAssistant) -> None:
    """Remove the entry, entities, system user and issues of the integration."""
    for entry in hass.config_entries.async_entries(CLOUD_DOMAIN):
        await hass.config_entries.async_remove(entry.entry_id)
    entity_registry = er.async_get(hass)
    for entity_id in _cloud_entities(hass):
        entity_registry.async_remove(entity_id)
    for user in await hass.auth.async_get_users():
        if user.system_generated and _CLOUD_NAME.fullmatch(user.name or ""):
            await hass.auth.async_remove_user(user)
    for domain, issue_id in list(ir.async_get(hass).issues):
        if domain == CLOUD_DOMAIN:
            ir.async_delete_issue(hass, domain, issue_id)


async def _async_rename_content_user(hass: HomeAssistant) -> None:
    """Rename the system user that is visible in the list of users."""
    old, new = _CONTENT_USER
    for user in await hass.auth.async_get_users():
        if user.system_generated and user.name == old:
            await hass.auth.async_update_user(user, name=new)
