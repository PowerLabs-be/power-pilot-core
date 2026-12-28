"""Add what a user of the cloud service has to a stopped Home Assistant.

Runs in a container on the config volume, after a first start of the official
image. The formats are those that image wrote itself, so this keeps working
when Home Assistant changes them, or fails here.
"""

from copy import deepcopy
import json
from pathlib import Path
import time

STORAGE = Path("/config/.storage")
CLOUD_ENTRY = "01CLOUD0000000000000000000"
CLOUD_USER = "c10d" * 8


def load(name: str) -> dict:
    """Read a storage file."""
    return json.loads((STORAGE / name).read_text())


def save(name: str, data: dict) -> None:
    """Write a storage file."""
    (STORAGE / name).write_text(json.dumps(data, indent=2))


def add_entries() -> None:
    """Log in to the cloud and link accounts through it."""
    store = load("core.config_entries")
    entries = store["data"]["entries"]
    template = next(entry for entry in entries if entry["domain"] == "sun")

    def add(domain: str, title: str, **changes: object) -> None:
        entry = deepcopy(template)
        entry.update(
            domain=domain, title=title, data={}, options={}, unique_id=None, version=1
        )
        entry.update(minor_version=1, source="user")
        entry.update(changes)
        entries.append(entry)

    def linked(scope: str) -> dict:
        return {
            "auth_implementation": "cloud",
            "token": {
                "access_token": "old",
                "refresh_token": "old-refresh",
                "expires_at": time.time() - 60,
                "expires_in": 3600,
                "scope": scope,
                "service": "x",
            },
        }

    add("cloud", "Home Assistant Link", entry_id=CLOUD_ENTRY, source="system")
    # Refresh works
    add(
        "netatmo",
        "Home Assistant Cloud",
        entry_id="01NETATMO00000000000000000",
        unique_id="netatmo",
        data=linked("read_station"),
    )
    # Refresh is refused, and there is no other way to sign in
    add(
        "spotify",
        "Listener",
        entry_id="01SPOTIFY00000000000000000",
        unique_id="listener",
        data={**linked("user-read-private"), "id": "listener", "name": "Listener"},
    )
    # Depends on cloud in its manifest
    add(
        "watts",
        "Watts",
        entry_id="01WATTS0000000000000000000",
        unique_id="watts",
        data=linked("openid"),
    )
    (phone,) = (entry for entry in entries if entry["domain"] == "mobile_app")
    phone["data"]["cloudhook_url"] = "https://hooks.nabu.casa/abc"
    save("core.config_entries", store)


def add_entities() -> None:
    """Add the speech engines, the AI task and the remote sensor."""
    store = load("core.entity_registry")
    entities = store["data"]["entities"]
    template = next(entity for entity in entities if entity["platform"] == "sun")
    for entity_id, unique_id in (
        ("stt.home_assistant_cloud", "cloud-speech-to-text"),
        ("tts.home_assistant_cloud", "cloud-text-to-speech"),
        ("ai_task.home_assistant_cloud_ai_task", "cloud-ai-task"),
        ("binary_sensor.remote_ui", "cloud-remote-ui-connectivity"),
    ):
        entity = deepcopy(template)
        entity.update(
            id=(unique_id.encode().hex() * 2)[:32],
            entity_id=entity_id,
            unique_id=unique_id,
            platform="cloud",
            config_entry_id=CLOUD_ENTRY if "remote" not in entity_id else None,
            device_id=None,
            original_name="Home Assistant Link",
        )
        entities.append(entity)
    save("core.entity_registry", store)
    save(
        "ai_task",
        {
            "version": 1,
            "minor_version": 1,
            "key": "ai_task",
            "data": {"gen_data_entity_id": "ai_task.home_assistant_cloud_ai_task"},
        },
    )


def add_pipelines() -> None:
    """Add the voice assistant the cloud login made, prefer it, and add a second."""
    store = load("assist_pipeline.pipelines")
    items = store["data"]["items"]
    pipeline = deepcopy(items[0])
    pipeline.update(
        id="01cloudpipeline00000000000",
        name="Home Assistant Cloud",
        language="nl",
        stt_engine="stt.home_assistant_cloud",
        stt_language="nl-BE",
        tts_engine="tts.home_assistant_cloud",
        tts_language="nl-BE",
        tts_voice="DenaNeural",
    )
    items.append(pipeline)
    # The wizard for voice devices makes one for each language
    items.append(
        {
            **pipeline,
            "id": "01cloudpipeline00000000001",
            "name": "Home Assistant Link 1",
        }
    )
    store["data"]["preferred_item"] = pipeline["id"]
    save("assist_pipeline.pipelines", store)


def add_user() -> None:
    """Add the admin user the cloud acts as."""
    store = load("auth")
    user = deepcopy(store["data"]["users"][0])
    user.update(
        id=CLOUD_USER,
        name="Home Assistant Cloud",
        system_generated=True,
        is_owner=False,
    )
    store["data"]["users"].append(user)
    save("auth", store)


def add_cloud_files() -> None:
    """Add the files that must stay for a way back."""
    save(
        "cloud",
        {
            "version": 1,
            "minor_version": 4,
            "key": "cloud",
            "data": {"username": "seed@example.com", "cloud_user": CLOUD_USER},
        },
    )
    folder = Path("/config/.cloud")
    folder.mkdir(exist_ok=True)
    (folder / "production_auth.json").write_text(
        '{"id_token": "seed", "access_token": "seed", "refresh_token": "seed"}'
    )


if __name__ == "__main__":
    add_entries()
    add_entities()
    add_pipelines()
    add_user()
    add_cloud_files()
