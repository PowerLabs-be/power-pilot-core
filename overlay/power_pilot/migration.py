"""Clean up what the cloud integration leaves behind in an existing installation.

Every step can run at each start: it does nothing when there is nothing left.
The files `.cloud/` and `.storage/cloud` are not touched, so going back to
Home Assistant stays possible. Nothing in Power Pilot reads them.
"""

import logging
import re
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import restore_state
from homeassistant.helpers.hassio import is_hassio
from homeassistant.loader import IntegrationNotFound, async_get_integration

from .const import CLOUD_BACKUP_AGENT, CLOUD_DOMAIN, DOMAIN

_LOGGER = logging.getLogger(__name__)

# Names the cloud integration gave to entries, users and voice assistants
_CLOUD_NAME = re.compile(r"Home Assistant (?:Cloud|Link)((?: \d+)?)")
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


def _async_create_notice(hass: HomeAssistant, issue: str, **placeholders: str) -> None:
    """Tell the user about a change, under Repairs."""
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue,
        is_fixable=True,
        # Survives a restart, until the user confirms it
        is_persistent=True,
        severity=ir.IssueSeverity.WARNING,
        translation_key=issue,
        translation_placeholders=placeholders,
    )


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
    _async_create_notice(hass, issue, backup_settings="/config/backup/settings")


def _cloud_entities(hass: HomeAssistant) -> set[str]:
    """Return the entities the cloud integration registered."""
    return {
        entry.entity_id
        for entry in er.async_get(hass).entities.values()
        if entry.platform == CLOUD_DOMAIN
    }


def _new_name(old: str, taken: set[str]) -> str:
    """Return our name for a voice assistant of the cloud, never one in use.

    An assistant that is called exactly "Home Assistant" keeps its name: it is
    not of the cloud, and automations can choose it by that name.
    """
    if not (match := _CLOUD_NAME.fullmatch(old)):
        return old
    new = f"Power Pilot{match[1]}"
    number = 0
    while new in taken:
        number += 1
        new = f"Power Pilot {number}"
    taken.add(new)
    return new


async def _async_migrate_voice_assistants(hass: HomeAssistant) -> None:
    """Take the cloud speech engines and names out of the voice assistants."""
    if "assist_pipeline" not in hass.config.components:
        return
    from homeassistant.components import assist_pipeline

    engines = {CLOUD_DOMAIN, *_cloud_entities(hass)}
    pipelines = assist_pipeline.async_get_pipelines(hass)
    taken = {pipeline.name for pipeline in pipelines}
    renamed: dict[str, str] = {}
    silent: list[str] = []
    updates: list[tuple[assist_pipeline.Pipeline, dict[str, Any]]] = []
    for pipeline in pipelines:
        changes: dict[str, Any] = {}
        if pipeline.stt_engine in engines:
            changes |= {"stt_engine": None, "stt_language": None}
        if pipeline.tts_engine in engines:
            changes |= {"tts_engine": None, "tts_language": None, "tts_voice": None}
        name = _new_name(pipeline.name, taken)
        if changes:
            silent.append(name)
        if pipeline.conversation_engine in engines:
            changes["conversation_engine"] = "conversation.home_assistant"
        if name != pipeline.name:
            changes["name"] = name
            # The first one counts when two have the same name
            renamed.setdefault(pipeline.name, name)
        if changes:
            updates.append((pipeline, changes))

    # Voice satellites remember their assistant by name, and go back to the
    # preferred one as soon as that name is gone
    restore = restore_state.async_get(hass)
    satellites = [
        (entity, renamed[entity.current_option])
        for entity in restore.entities.values()
        if isinstance(entity, assist_pipeline.AssistPipelineSelect)
        and entity.current_option in renamed
    ]
    # A satellite that connects later reads its choice here
    for stored in (
        *restore.last_states_by_entity_id.values(),
        *restore.last_states_by_entity_registry_id.values(),
    ):
        state = stored.state
        if (
            state.domain == "select"
            and state.state in renamed
            and assist_pipeline.OPTION_PREFERRED in state.attributes.get("options", ())
        ):
            stored.state = State(
                state.entity_id, renamed[state.state], state.attributes
            )

    for pipeline, changes in updates:
        await assist_pipeline.async_update_pipeline(hass, pipeline, **changes)
    if silent:
        _async_create_notice(
            hass,
            "voice_assistants_without_speech",
            assistants=", ".join(silent),
            voice_assistants="/config/voice-assistants/assistants",
        )
    for entity, name in satellites:
        await entity.async_select_option(name)
    if renamed:
        # Now, and not in 15 minutes: the power can go out before that
        await restore.async_dump_states()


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
