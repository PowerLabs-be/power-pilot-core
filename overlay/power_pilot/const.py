"""Constants of the Power Pilot integration."""

from pathlib import Path
from typing import Final

DOMAIN: Final = "power_pilot"

# Keep refreshing accounts that were linked through account linking before the
# move to Power Pilot. False stops all contact with that server: the affected
# integrations then ask to sign in again and explain why that is not possible.
KEEP_EXISTING_ACCOUNT_LINKS: Final = True
ACCOUNT_LINK_URL: Final = "https://account-link.nabucasa.com"

# Domain and backup agent of the integration that is not part of Power Pilot
CLOUD_DOMAIN: Final = "cloud"
CLOUD_BACKUP_AGENT: Final = "cloud.cloud"

VERSION_URL: Final = (
    "https://raw.githubusercontent.com/PowerLabs-be/power-pilot-version/master"
)

# Domains that show our own images instead of those of the brands repository
BRANDED_DOMAINS: Final = frozenset({"hassio", "homeassistant", DOMAIN})
BRAND_IMAGES: Final = Path(__file__).parent / "brand"
