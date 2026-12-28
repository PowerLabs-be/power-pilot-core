"""The name rule: what is called Power Pilot and what keeps its real name.

Used while the image is built (translations) and at runtime (texts that come
from outside, such as alerts and Supervisor errors). No imports from Home
Assistant here, the build runs this file on its own.
"""

import re

_SEP = r"[ \u00a0-]"

# Hardware, the phone apps and external services keep their real name.
# No word boundary at the end: some languages glue endings to a name.
_KEEP = re.compile(
    rf"""https?://\S+
    |My{_SEP}Home{_SEP}Assistant
    |Home{_SEP}Assistant{_SEP}(?:
        (?:Sky)?Connect(?!ion)|Green|Yellow|Blue(?!tooth)|Voice|Glow
        |Cast|Companion|iOS|Android|Community|China|Analytics
    )""",
    re.VERBOSE,
)
# Lenient about spelling: translations contain a few typos and odd forms.
# French writes "d'Home Assistant", but "de Power Pilot".
_NAME = re.compile(r"(?:\b([dD])['\u2019])?Home([ \u00a0-]?)[Aa]ssist(?:an[tcd]?|nt)")
_CLOUD_SERVICE = re.compile(
    rf"(?:Home{_SEP}Assistant|Power{_SEP}Pilot){_SEP}(?:Cloud|Link(?!e))"
    r"|Nabu[ \u00a0-]?Casa(?: Cloud)?"
)


def _outside_kept(text: str, replace_part: object) -> str:
    """Apply a replacement to everything except the names to keep."""
    result: list[str] = []
    position = 0
    for match in _KEEP.finditer(text):
        result += (replace_part(text[position : match.start()]), match[0])
        position = match.end()
    return "".join((*result, replace_part(text[position:])))


def names_cloud_service(text: str) -> bool:
    """Return if a text names the cloud service, under its own or our name."""
    return _CLOUD_SERVICE.search(text) is not None


def has_name(text: str) -> bool:
    """Return if a text contains the original product name."""
    return _NAME.search(text) is not None


def brand(text: str) -> str:
    """Apply the name rule."""
    return _outside_kept(
        text,
        lambda part: _NAME.sub(
            lambda m: f"{m[1] + 'e ' if m[1] else ''}Power{m[2] or ' '}Pilot", part
        ),
    )


def brand_external(text: str) -> str:
    """Apply the name rule to a text we did not write.

    The cloud service is not part of Power Pilot, so it is not named either.
    """
    return brand(_CLOUD_SERVICE.sub("cloud service", text))
