# check=skip=InvalidDefaultArgInFrom
# Power Pilot Core: the official Home Assistant image of one machine, plus our layer.
#
# Input next to this file: dist/home_assistant_frontend-<version>-py3-none-any.whl
# Use build.sh, it fills in the arguments from pins.json.
ARG BUILD_FROM
FROM ${BUILD_FROM} AS fixed

# Our own fixes to the code of Home Assistant. Nothing happens without fixes.
RUN --mount=type=bind,target=/tmp/power-pilot \
    PYTHONDONTWRITEBYTECODE=1 python3 -uP /tmp/power-pilot/transform/fixes.py \
        /usr/src/homeassistant


FROM fixed AS core

ARG BUILD_VERSION
# Empty for every real build. "--skip-frontend-names" allows a test build with
# the official frontend.
ARG GATE_OPTIONS=""

# hadolint ignore=SC2086
RUN --mount=type=bind,target=/tmp/power-pilot \
    set -eu; \
    root=/usr/src/homeassistant; \
    transform=/tmp/power-pilot/transform; \
    pins=/tmp/power-pilot/pins.json; \
    export PYTHONDONTWRITEBYTECODE=1; \
    uv pip install --no-deps --no-index \
        /tmp/power-pilot/dist/home_assistant_frontend-*.whl; \
    python3 -P "${transform}/apply.py" "${root}" "${pins}" "${BUILD_VERSION}"; \
    python3 -P "${transform}/gate.py" "${root}" "${pins}" ${GATE_OPTIONS}; \
    cp /tmp/power-pilot/NOTICE "${root}/NOTICE"; \
    unset PYTHONDONTWRITEBYTECODE; \
    python3 -m compileall -q "${root}/homeassistant"

# The Supervisor reads the installed version from io.hass.version, so it must be
# equal to the tag. The other io.hass labels come from the official image.
LABEL \
    io.hass.version="${BUILD_VERSION}" \
    org.opencontainers.image.authors="Power Labs, based on work by The Home Assistant Authors" \
    org.opencontainers.image.description="Power Pilot Core, based on Home Assistant Core. Not affiliated with or endorsed by the Open Home Foundation or Nabu Casa." \
    org.opencontainers.image.documentation="https://github.com/PowerLabs-be/power-pilot-core" \
    org.opencontainers.image.licenses="Apache-2.0" \
    org.opencontainers.image.source="https://github.com/PowerLabs-be/power-pilot-core" \
    org.opencontainers.image.title="Power Pilot Core" \
    org.opencontainers.image.url="https://github.com/PowerLabs-be/power-pilot-core" \
    org.opencontainers.image.vendor="Power Labs" \
    org.opencontainers.image.version="${BUILD_VERSION}"


# Only for the tests in tests/image, never published
FROM core AS test
COPY tests/image/requirements.txt /tmp/requirements.txt
RUN UV_EXTRA_INDEX_URL="" uv pip install -r /tmp/requirements.txt


# Home Assistant's own tests for our fixes, never published. Without our name and
# texts, because those tests expect the original ones. build.sh fills in "source".
FROM fixed AS fixes-test
WORKDIR /usr/src/homeassistant
COPY --from=source . .
RUN set -eu; \
    UV_EXTRA_INDEX_URL="" uv pip install \
        --config-settings editable_mode=compat \
        -r requirements_test.txt -e packages/hassfest -e packages/pytest-homeassistant; \
    # The tests expect only English, with the texts of the source
    find homeassistant -path "*/translations/*.json" -delete; \
    python3 -m script.translations develop --all


# The default target
FROM core
