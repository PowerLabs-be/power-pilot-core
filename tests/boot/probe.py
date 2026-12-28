"""Talk to a running Core over its own API, from inside its container.

usage: probe.py <action>, prints one JSON document
"""

import asyncio
import json
from pathlib import Path
import sys
import time
from typing import Any

import aiohttp

URL = "http://localhost:8123"
CLIENT_ID = f"{URL}/"
TOKEN_FILE = Path("/config/.pp-test-token")
HISTORY = "sensor.seeded_history"
START_TIMEOUT = 240


class Core:
    """A small API client."""

    def __init__(self, session: aiohttp.ClientSession) -> None:
        """Initialize."""
        self.session = session
        self.token = TOKEN_FILE.read_text() if TOKEN_FILE.exists() else ""
        self.message_id = 0

    async def http(self, method: str, path: str, body: Any = None) -> Any:
        """Do a request with the token."""
        headers = {"Authorization": f"Bearer {self.token}"} if self.token else {}
        async with self.session.request(
            method, URL + path, json=body, headers=headers
        ) as response:
            text = await response.text()
            if response.status >= 400:
                raise RuntimeError(f"{method} {path}: {response.status} {text}")
            return json.loads(text) if text else None

    async def connect(self) -> None:
        """Open the websocket."""
        self.ws = await self.session.ws_connect(f"{URL}/api/websocket", max_msg_size=0)
        await self.ws.receive_json()
        await self.ws.send_json({"type": "auth", "access_token": self.token})
        assert (await self.ws.receive_json())["type"] == "auth_ok"

    async def ask(self, command: str, **data: Any) -> Any:
        """Send a websocket command, return the result or the error."""
        self.message_id += 1
        await self.ws.send_json({"id": self.message_id, "type": command, **data})
        while True:
            message = await self.ws.receive_json()
            if message["id"] != self.message_id:
                continue
            if message["type"] == "event":  # system_health answers with events
                return message
            if not message["success"]:
                return {"error": message["error"]}
            if command != "system_health/info":
                return message["result"]

    async def wait_until_running(self) -> None:
        """Wait until the start is complete."""
        deadline = time.monotonic() + START_TIMEOUT
        while True:
            try:
                state = (await self.http("GET", "/api/config"))["state"]
            except (aiohttp.ClientError, RuntimeError) as err:
                state = repr(err)
            if state in ("RUNNING", "recovery"):
                return
            if time.monotonic() > deadline:
                raise TimeoutError(f"Core did not start: {state}")
            await asyncio.sleep(1)


async def onboard(core: Core) -> dict:
    """Create the owner, a long-lived token and some data."""
    deadline = time.monotonic() + START_TIMEOUT
    while True:
        try:
            result = await core.http(
                "POST",
                "/api/onboarding/users",
                {
                    "name": "Owner",
                    "username": "owner",
                    "password": "pp-test-owner",
                    "client_id": CLIENT_ID,
                    "language": "nl",
                },
            )
            break
        except aiohttp.ClientError, RuntimeError:
            if time.monotonic() > deadline:
                raise
            await asyncio.sleep(1)
    async with core.session.post(
        f"{URL}/auth/token",
        data={
            "grant_type": "authorization_code",
            "code": result["auth_code"],
            "client_id": CLIENT_ID,
        },
    ) as response:
        core.token = (await response.json())["access_token"]
    await core.http("POST", "/api/onboarding/core_config")
    await core.http("POST", "/api/onboarding/analytics")
    await core.http(
        "POST",
        "/api/onboarding/integration",
        {"client_id": CLIENT_ID, "redirect_uri": CLIENT_ID},
    )
    await core.wait_until_running()
    await core.connect()
    core.token = await core.ask(
        "auth/long_lived_access_token", client_name="test", lifespan=2
    )
    TOKEN_FILE.write_text(core.token)
    return {"components": (await core.http("GET", "/api/config"))["components"]}


async def back_up_to_cloud(core: Core) -> dict:
    """Choose the cloud as the only location for backups."""
    return await core.ask(
        "backup/config/update",
        agents={"cloud.cloud": {"protected": True}},
        create_backup={"agent_ids": ["cloud.cloud"], "password": "abcd-efgh"},
        automatic_backups_configured=True,
    )


async def fill(core: Core) -> dict:
    """Give a new installation some history and the settings of a cloud user."""
    for value in range(1, 6):
        await core.http("POST", f"/api/states/{HISTORY}", {"state": str(value)})
        await asyncio.sleep(0.3)
    phone = await core.http(
        "POST",
        "/api/mobile_app/registrations",
        {
            "device_id": "phone",
            "app_id": "io.homeassistant.companion.android",
            "app_name": "Home Assistant",
            "app_version": "1",
            "device_name": "Phone",
            "manufacturer": "x",
            "model": "y",
            "os_name": "Android",
            "os_version": "1",
            "supports_encryption": False,
            "app_data": {},
        },
    )
    backup = await back_up_to_cloud(core)
    analytics = await core.ask(
        "analytics/preferences", preferences={"base": True, "usage": True}
    )
    await asyncio.sleep(6)  # The recorder commits every 5 seconds
    return {"phone": phone, "backup": backup, "analytics": analytics}


async def flow(core: Core, handler: str, **data: Any) -> dict:
    """Start the flow to add an integration and return where it ends."""
    return await core.http(
        "POST", "/api/config/config_entries/flow", {"handler": handler, **data}
    )


async def reauth(core: Core, domain: str) -> dict:
    """Press submit in the sign-in dialog of a linked account."""
    for _ in range(30):
        for item in await core.ask("config_entries/flow/progress"):
            if item["handler"] == domain and item["context"]["source"] == "reauth":
                return await core.http(
                    "POST", f"/api/config/config_entries/flow/{item['flow_id']}", {}
                )
        await asyncio.sleep(1)
    return {"error": "no sign-in was asked"}


async def image(core: Core, path: str) -> dict:
    """Download an image of the brands integration."""
    async with core.session.get(
        URL + path, headers={"Authorization": f"Bearer {core.token}"}
    ) as response:
        data = await response.read()
        return {"status": response.status, "size": len(data)}


async def report(core: Core) -> dict:
    """Collect everything the test looks at."""
    config = await core.http("GET", "/api/config")
    if config["recovery_mode"]:
        return {"config": config}
    for _ in range(30):  # The clean-up runs right after the start
        pipelines = await core.ask("assist_pipeline/pipeline/list")
        entries = await core.ask("config_entries/get")
        if not any(entry["domain"] == "cloud" for entry in entries):
            break
        await asyncio.sleep(1)
    await asyncio.sleep(2)
    history = await core.http(
        "GET", f"/api/history/period?filter_entity_id={HISTORY}&no_attributes"
    )
    manifest = await core.http("GET", "/manifest.json")
    images = [image["src"] for image in manifest["icons"] + manifest["screenshots"]]
    translations = await core.ask(
        "frontend/get_translations",
        language="nl",
        category="issues",
        integration=["power_pilot"],
    )
    return {
        "config": config,
        "entries": entries,
        "pipelines": pipelines,
        "entities": await core.ask("config/entity_registry/list"),
        "devices": await core.ask("config/device_registry/list"),
        "states": await core.http("GET", "/api/states"),
        "users": await core.ask("config/auth/list"),
        "backup": await core.ask("backup/config/info"),
        "issues": (await core.ask("repairs/list_issues"))["issues"],
        "issue_texts": translations["resources"],
        "notifications": await core.ask("persistent_notification/get"),
        "labs": await core.ask("labs/list"),
        "ai_task": await core.ask("ai_task/preferences/get"),
        "log": await core.ask("system_log/list"),
        "history": [state["state"] for series in history for state in series],
        "manifest": manifest,
        "icons": {
            domain: await image(core, f"/api/brands/integration/{domain}/icon.png")
            for domain in ("homeassistant", "hassio")
        },
        "assets": {
            path: (await core.session.get(URL + path)).status
            for path in ("/", "/static/icons/favicon.ico", *images)
        },
    }


async def sign_in(core: Core) -> dict:
    """Try to sign in where only the old link or no link is possible."""
    texts = await core.ask(
        "frontend/get_translations",
        language="nl",
        category="config",
        integration=["power_pilot", "homeassistant", "abrp"],
    )
    return {
        "reauth_spotify": await reauth(core, "spotify"),
        "new_spotify": await flow(core, "spotify"),
        "new_watts": await flow(core, "watts"),
        "new_abrp": await flow(core, "abrp"),
        "texts": texts["resources"],
    }


async def confirm_issues(core: Core) -> list[dict]:
    """Confirm all our repair notices."""
    results = []
    for issue in (await core.ask("repairs/list_issues"))["issues"]:
        if issue["domain"] == "power_pilot":
            start = await core.http(
                "POST",
                "/api/repairs/issues/fix",
                {"handler": "power_pilot", "issue_id": issue["issue_id"]},
            )
            flow = f"/api/repairs/issues/fix/{start['flow_id']}"
            results.append({"start": start, "end": await core.http("POST", flow, {})})
    return results


async def supervisor(core: Core) -> dict:
    """Look at what depends on the Supervisor."""
    health = {}
    message = await core.ask("system_health/info")
    health = message["event"]["data"].get("hassio", {}).get("info", {})
    return {
        "health": health,
        "error": await core.ask(
            "supervisor/api", endpoint="/test/missing", method="get"
        ),
    }


ACTIONS = {
    "back_up_to_cloud": back_up_to_cloud,
    "confirm_issues": confirm_issues,
    "fill": fill,
    "onboard": onboard,
    "report": report,
    "sign_in": sign_in,
    "supervisor": supervisor,
}


async def main(action: str) -> None:
    """Run one action."""
    async with aiohttp.ClientSession() as session:
        core = Core(session)
        if action != "onboard":
            await core.wait_until_running()
            await core.connect()
        print(json.dumps(await ACTIONS[action](core)))


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
