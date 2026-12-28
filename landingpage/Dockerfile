# check=skip=InvalidDefaultArgInFrom
# The page a new device shows while it downloads Power Pilot Core: the server of
# the official landing page image, with the pages of our frontend release.
#
# Input: dist/home_assistant_frontend_landingpage-<version>.tar.gz
ARG BUILD_FROM
FROM ${BUILD_FROM} AS official

# Start empty, the official pages must not stay behind
FROM scratch

ARG BUILD_ARCH
ARG BUILD_MACHINE

COPY --from=official /usr/bin/landingpage /usr/bin/landingpage
ADD dist/home_assistant_frontend_landingpage-*.tar.gz /usr/share/www/
COPY LICENSE.md NOTICE /usr/share/doc/power-pilot/

WORKDIR /
ENTRYPOINT ["/usr/bin/landingpage"]

# The Supervisor recognizes the page by its type, older ones by its version
LABEL \
    io.hass.arch="${BUILD_ARCH}" \
    io.hass.machine="${BUILD_MACHINE}" \
    io.hass.type="landingpage" \
    io.hass.version="landingpage" \
    org.opencontainers.image.authors="Power Labs, based on work by The Home Assistant Authors" \
    org.opencontainers.image.description="Power Pilot first boot page, based on the Home Assistant landing page. Not affiliated with or endorsed by the Open Home Foundation or Nabu Casa." \
    org.opencontainers.image.licenses="Apache-2.0" \
    org.opencontainers.image.source="https://github.com/PowerLabs-be/power-pilot-core" \
    org.opencontainers.image.title="Power Pilot first boot page" \
    org.opencontainers.image.vendor="Power Labs"
