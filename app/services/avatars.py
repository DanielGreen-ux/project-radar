"""Avatar helpers.

Initials only: two letters taken from the public pseudonym, so nothing has to be
uploaded, stored, moderated or re-encoded. Uploaded pictures are a separate
piece of work and would need image storage this module deliberately does not
touch.

Two letters because a single one is ambiguous once a site has more than a few
accounts; the second letter comes from the second word when there is one.
"""
from __future__ import annotations

import re

# Names arrive as display names, which are free text, and fall back to email
# addresses, which contain punctuation. Split on anything that separates words.
_SPLIT = re.compile(r"[\s._\-+/@,]+")


def avatar_initials(name: object) -> str:
    """Return one or two uppercase letters, or "?" when there is no name.

    "Daniel Green"  -> "DG"
    "daniel@x.com"  -> "DA"   (local part only; the domain is not a surname)
    "NightOwl"      -> "NO"
    ""              -> "?"
    """
    text = str(name or "").strip()
    if not text:
        return "?"
    # An email address is not a name: keep the local part and drop the domain,
    # otherwise every gmail user gets "DG" from "gmail".
    if "@" in text:
        text = text.split("@", 1)[0]
    parts = [p for p in _SPLIT.split(text) if p]
    if not parts:
        return "?"
    if len(parts) >= 2:
        head = parts[0][:1] + parts[1][:1]
    else:
        head = parts[0][:2]

    # Names are free text. "**Bob**" would otherwise render two asterisks and
    # "!!!", nothing but punctuation. Keep the letters and digits; drop the rest
    # and fall through to the next character if that empties it.
    letters = "".join(ch for ch in head if ch.isalnum())
    if not letters:
        letters = next((ch for ch in parts[0] if ch.isalnum()), "")
    return letters.upper() if letters else "?"
