# shellcheck shell=bash
UPSTREAM_URL="${UPSTREAM_URL:-https://github.com/home-assistant/core}"
PINNED="${PINNED:-$(python3 pins.py core)}"
