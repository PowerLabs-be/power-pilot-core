"""Everything a Core under test can reach: it runs on a network without internet.

- DNS: writes down every name that is asked for, and only knows our own servers
- account linking: refreshes the token of netatmo, refuses all others
- alerts: one alert that names Home Assistant and its cloud service
- Supervisor: a Power Pilot OS that has updates and is "unsupported"

Runs in a container of the image under test, for its Python packages.
"""

import asyncio
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import socket
import ssl
import sys

from aiohttp import web
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID

SHARED = Path("/shared")
ACCOUNT_LINK = "account-link.nabucasa.com"
ALERTS = "alerts.home-assistant.io"
HOSTS = (ACCOUNT_LINK, ALERTS)
ALERT = {
    "id": "seeded",
    "title": "Update Home Assistant",
    "content": "Home Assistant Cloud and the Home Assistant Companion app changed. "
    "Read https://www.home-assistant.io/x",
    "created": "2026-12-01T00:00:00.000Z",
    "updated": "2026-12-01T00:00:00.000Z",
    "filename": "seeded.markdown",
    "integrations": [{"package": "mobile_app"}, {"package": "backup"}],
}

CORE = {
    "version": "2026.12.4",
    "version_latest": "2026.12.4.1",
    "update_available": True,
    "machine": "raspberrypi5-64",
    "ip_address": "172.30.32.1",
    "arch": "aarch64",
    "image": "ghcr.io/powerlabs-be/raspberrypi5-64-power-pilot-core",
    "boot": True,
    "port": 8123,
    "ssl": False,
    "watchdog": True,
    "audio_input": None,
    "audio_output": None,
    "backups_exclude_database": False,
    "duplicate_log_file": False,
}
STATS = {
    "cpu_percent": 1.0,
    "memory_usage": 1,
    "memory_limit": 2,
    "memory_percent": 50.0,
    "network_rx": 1,
    "network_tx": 1,
    "blk_read": 1,
    "blk_write": 1,
}
SUPERVISOR = {
    "info": {
        "supervisor": "2026.12.5.dev1601",
        "homeassistant": "2026.12.4",
        "hassos": "19.0",
        "docker": "29.0.0",
        "hostname": "homeassistant",
        "operating_system": "Power Pilot OS 19.0",
        "features": ["reboot", "shutdown", "haos"],
        "machine": "raspberrypi5-64",
        "machine_id": "0",
        "arch": "aarch64",
        "state": "running",
        "supported_arch": ["aarch64"],
        "supported": False,
        "channel": "stable",
        "logging": "info",
        "timezone": "Europe/Brussels",
    },
    "available_updates": {"available_updates": []},
    "core/info": CORE,
    "core/stats": STATS,
    "supervisor/stats": STATS,
    "supervisor/ping": {},
    "supervisor/info": {
        "version": "2026.12.5.dev1601",
        "version_latest": "2027.01.0",
        "update_available": True,
        "channel": "stable",
        "arch": "aarch64",
        "supported": False,
        "healthy": True,
        "ip_address": "172.30.32.2",
        "timezone": "Europe/Brussels",
        "logging": "info",
        "debug": False,
        "debug_block": False,
        "diagnostics": True,
        "auto_update": True,
        "country": "BE",
        "detect_blocking_io": False,
        "feature_flags": {},
    },
    "host/info": {
        "agent_version": "1.7.0",
        "apparmor_version": "3.1",
        "chassis": "embedded",
        "virtualization": "",
        "cpe": "cpe:2.3:o:home-assistant:haos:19.0:*:production:*:*:*:rpi5-64:*",
        "deployment": "production",
        "disk_free": 50.0,
        "disk_total": 100.0,
        "disk_used": 50.0,
        "disk_life_time": None,
        "features": ["reboot", "shutdown", "haos"],
        "hostname": "homeassistant",
        "llmnr_hostname": "homeassistant",
        "kernel": "6.12",
        "operating_system": "Power Pilot OS 19.0",
        "timezone": "Europe/Brussels",
        "dt_utc": "2026-12-28T12:00:00+00:00",
        "dt_synchronized": True,
        "use_ntp": True,
        "startup_time": 1.0,
        "boot_timestamp": 1,
        "broadcast_llmnr": True,
        "broadcast_mdns": True,
    },
    "os/info": {
        "version": "19.0",
        "version_latest": "19.1",
        "version_pending": None,
        "update_available": True,
        "board": "rpi5-64",
        "boot": "A",
        "data_disk": "x",
        "boot_slots": {},
    },
    "network/info": {
        "interfaces": [],
        "docker": {
            "interface": "hassio",
            "address": "172.30.32.0/23",
            "gateway": "172.30.32.1",
            "dns": "172.30.32.3",
        },
        "host_internet": True,
        "supervisor_internet": True,
    },
    "resolution/info": {
        # The first two are always there on Power Pilot OS, the last is a real one
        "unsupported": [
            "custom_update_source",
            "home_assistant_core_custom_image",
        ],
        "unhealthy": [],
        "issues": [],
        "suggestions": [],
        "checks": [],
    },
    "os/boards/raspberrypi/firmware": {
        "current_version": "1",
        "latest_version": "1",
        "update_available": False,
        "update_blocked": False,
        "update_pending": False,
        "blocked_reason": None,
    },
    "jobs/info": {"ignore_conditions": [], "jobs": []},
    "mounts": {"default_backup_mount": None, "mounts": []},
    "ingress/panels": {"panels": {}},
    "discovery": {"discovery": [], "services": {}},
    "addons": {"addons": []},
    "store": {"addons": [], "repositories": []},
    "store/addons": {"addons": []},
    "store/repositories": [],
    "backups": {"backups": []},
    "backups/info": {"backups": [], "days_until_stale": 30},
}


def log(server: str, **data: object) -> None:
    """Write down what was asked."""
    with (SHARED / f"{server}.jsonl").open("a") as file:
        file.write(json.dumps(data) + "\n")


class Dns(asyncio.DatagramProtocol):
    """Answer A queries for our own servers and refuse everything else."""

    def __init__(self, address: str) -> None:
        """Initialize."""
        self.address = socket.inet_aton(address)

    def connection_made(self, transport: asyncio.DatagramTransport) -> None:
        """Store the transport."""
        self.transport = transport

    def datagram_received(self, data: bytes, client: tuple[str, int]) -> None:
        """Answer a query."""
        labels, position = [], 12
        while length := data[position]:
            labels.append(data[position + 1 : position + 1 + length].decode())
            position += length + 1
        question = data[12 : position + 5]
        name = ".".join(labels).lower()
        is_a = data[position + 1 : position + 3] == b"\x00\x01"
        log("dns", name=name)
        known = name in HOSTS
        answer = b""
        if known and is_a:
            answer = b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04" + self.address
        flags = b"\x81\x80" if known else b"\x81\x83"
        counts = b"\x00\x01" + bytes([0, int(bool(answer))]) + b"\x00\x00\x00\x00"
        self.transport.sendto(data[:2] + flags + counts + question + answer, client)


def make_certificate() -> ssl.SSLContext:
    """Make a certificate for our servers that Core trusts."""
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, ACCOUNT_LINK)])
    now = datetime.now(UTC)
    certificate = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - timedelta(days=1))
        .not_valid_after(now + timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName(host) for host in HOSTS]),
            critical=False,
        )
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(key, hashes.SHA256())
    )
    pem = certificate.public_bytes(serialization.Encoding.PEM)
    (SHARED / "ca.pem").write_bytes(pem)
    Path("/tmp/key.pem").write_bytes(
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
    )
    context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
    context.load_cert_chain(SHARED / "ca.pem", "/tmp/key.pem")
    return context


async def refresh_token(request: web.Request) -> web.Response:
    """Refresh one token, refuse all others."""
    service = request.match_info["service"]
    body = await request.json()
    log("account_link", service=service, body=body)
    if service != "netatmo":
        return web.json_response({"message": "invalid_grant"}, status=400)
    return web.json_response(
        {
            "access_token": "fresh",
            "refresh_token": "fresh-refresh",
            "expires_in": 10800,
            "scope": "read_station",
            "token_type": "bearer",
        }
    )


async def alerts(request: web.Request) -> web.Response:
    """Return the list with one alert, or that alert."""
    return web.json_response([ALERT] if request.path == "/alerts.json" else ALERT)


async def supervisor(request: web.Request) -> web.Response:
    """Answer like the Supervisor."""
    path = request.path.strip("/")
    body = await request.text()
    log("supervisor", method=request.method, path=path, body=body)
    if path == "test/unsupported":
        SUPERVISOR["resolution/info"]["unsupported"].append(body)
        return web.Response()
    if request.method == "GET" and path in SUPERVISOR:
        return web.json_response({"result": "ok", "data": SUPERVISOR[path]})
    if request.method == "POST" and path in ("core/options", "supervisor/options"):
        return web.json_response({"result": "ok", "data": {}})
    return web.json_response(
        {"result": "error", "message": f"Home Assistant Core has no {path}"}, status=400
    )


async def serve(
    handler: web.Application, port: int, tls: ssl.SSLContext | None
) -> None:
    """Start one web server."""
    runner = web.AppRunner(handler)
    await runner.setup()
    await web.TCPSite(runner, "0.0.0.0", port, ssl_context=tls).start()


async def main() -> None:
    """Start all servers."""
    internet = web.Application()
    internet.router.add_post("/refresh_token/{service}", refresh_token)
    internet.router.add_get("/alerts.json", alerts)
    internet.router.add_get("/alerts/seeded.json", alerts)
    await serve(internet, 443, make_certificate())
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", supervisor)
    await serve(app, 80, None)
    address = socket.gethostbyname(socket.gethostname())
    await asyncio.get_running_loop().create_datagram_endpoint(
        lambda: Dns(address), local_addr=("0.0.0.0", 53)
    )
    (SHARED / "address").write_text(address)
    await asyncio.Event().wait()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
