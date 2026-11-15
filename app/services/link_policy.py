"""Outbound link policy for opportunity pages.

Two kinds of outbound link appear on an opportunity page, and they are treated
differently on purpose:

* **Source attribution** — "where this listing came from". Always a normal,
  followed link (`rel="noopener noreferrer"`). Sources such as Web3.Career,
  RemoteOK and Remotive require attribution traffic as a condition of API
  access, and crediting a source is honest regardless.

* **Destination** — the opportunity's own apply/outbound URL. `nofollow` by
  default, because Radar has not vetted that destination and must not lend it
  ranking signal.

The one documented exception: Web3.Career's terms require the `apply_url` to be
a *follow* link ("with rel follow, without nofollow"). Rather than weaken the
policy everywhere, the exception is scoped to sources whose published terms
demand it, and it is visible in the markup via `data-follow-required`.

Keep this list short and evidence-based: every entry is a written obligation,
not a preference.
"""
from __future__ import annotations

from urllib.parse import urlsplit

# Sources whose terms require a followed apply_url. Quotes/evidence live in
# PHASE6_SOURCE_OPTIONS.md and WHERE_WE_LEFT_OFF.md.
FOLLOW_REQUIRED_DESTINATION_HOSTS = frozenset({"web3.career", "www.web3.career"})

SOURCE_REL = "noopener noreferrer"
DESTINATION_REL = "noopener noreferrer nofollow"
DESTINATION_REL_FOLLOWED = "noopener noreferrer"


def _host(url: str | None) -> str:
    if not url:
        return ""
    try:
        return (urlsplit(url).hostname or "").lower()
    except ValueError:
        return ""


def source_requires_followed_destination(source_urls) -> bool:
    """True when any source is one whose terms require a followed apply link."""
    return any(
        _host(url) in FOLLOW_REQUIRED_DESTINATION_HOSTS
        for url in source_urls
        if isinstance(url, str)
    )


def destination_rel(*, follow_required: bool) -> str:
    return DESTINATION_REL_FOLLOWED if follow_required else DESTINATION_REL


__all__ = [
    "FOLLOW_REQUIRED_DESTINATION_HOSTS",
    "SOURCE_REL",
    "DESTINATION_REL",
    "DESTINATION_REL_FOLLOWED",
    "source_requires_followed_destination",
    "destination_rel",
]
