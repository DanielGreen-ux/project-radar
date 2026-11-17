"""Non-blocking, human-facing review cues derived from staged text and URLs.

These cues are not fraud findings, do not change verification status, and are
never copied into public opportunity content. They are computed only for the
private admin review screen.
"""
from __future__ import annotations

import re
from urllib.parse import urlsplit

_EMPLOYER_SITE_LINE_RE = re.compile(
    r"(?im)^\s*Employer website as listed by Web3\.Career:\s*(https://\S+)\s*$"
)
_WALLET_SIGNING_TERMS = (
    "connect your wallet",
    "connect wallet",
    "sign this transaction",
    "sign a transaction",
    "sign transactions",
    "approve this transaction",
)


def _host(url: str | None) -> str | None:
    if not url:
        return None
    try:
        parsed = urlsplit(url)
        host = (parsed.hostname or "").rstrip(".").lower()
    except ValueError:
        return None
    return host or None


def _same_site(first: str, second: str) -> bool:
    return (
        first == second
        or first.endswith("." + second)
        or second.endswith("." + first)
    )


def preliminary_review_flags(
    *,
    description: str | None,
    source_url: str | None,
    destination_url: str | None,
) -> tuple[str, ...]:
    """Return transient admin cues; never label a candidate fraudulent."""
    flags: list[str] = []
    text = (description or "").casefold()
    if any(term in text for term in _WALLET_SIGNING_TERMS):
        flags.append(
            "Wallet or transaction-signing language detected; assess the exact request. "
            "This is a preliminary cue, not a fraud finding."
        )

    employer_match = _EMPLOYER_SITE_LINE_RE.search(description or "")
    employer_url = employer_match.group(1) if employer_match else None
    urls = (source_url, destination_url, employer_url)
    hosts = [host for url in urls if (host := _host(url))]
    if any(any(label.startswith("xn--") for label in host.split(".")) for host in hosts):
        flags.append(
            "A punycode/IDN hostname is present; visually verify the domain. "
            "This cue does not establish malicious intent."
        )

    employer_host = _host(employer_url)
    destination_host = _host(destination_url)
    if employer_host and destination_host and not _same_site(employer_host, destination_host):
        flags.append(
            "The application host differs from the listed employer website; verify the relationship. "
            "A third-party application provider may be legitimate."
        )
    return tuple(flags)
