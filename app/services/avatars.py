"""Avatar helpers.

Initials only. Nothing is uploaded, stored, moderated or re-encoded here;
uploaded pictures are a separate piece of work that writes through the image
store, and that path is not touched by this module.

Two rules worth stating because they are policy, not cosmetics:

  * Initials never come from an email address. Display names are pseudonyms
    here, and a persona should not leak the local part of a login.
  * A name with no usable letters gets a neutral person glyph, not a letter.
    "Anonymous" is a placeholder, not a pseudonym, so it does not become "AN".
"""
from __future__ import annotations

import re
from markupsafe import Markup

# Person glyph, drawn rather than an emoji so it inherits currentColor and does
# not depend on a font having an emoji set installed.
GLYPH = Markup(
    '<svg viewBox="0 0 24 24" width="58%" height="58%" fill="currentColor" '
    'aria-hidden="true" focusable="false">'
    '<circle cx="12" cy="8.6" r="3.7"/>'
    '<path d="M12 13.9c-3.9 0-7 2.4-7 5.4 0 .5.4.9.9.9h12.2c.5 0 .9-.4.9-.9'
    ' 0-3-3.1-5.4-7-5.4z"/>'
    "</svg>"
)

# Placeholders that are not a name anyone chose. Compared case-insensitively,
# after stripping punctuation.
NOT_A_NAME = frozenset({"anonymous", "anon", "unknown", "user", "guest", "n a", "na"})

_SPLIT = re.compile(r"[\s._\-+/@,]+")


def _usable(text: str) -> bool:
    """True when this is a real pseudonym rather than a placeholder."""
    key = "".join(ch for ch in text.lower() if ch.isalnum() or ch == " ").strip()
    key = " ".join(key.split())
    return bool(key) and key not in NOT_A_NAME


def avatar_initials(name: object) -> str:
    """One or two uppercase letters, or "" when a glyph should be shown instead.

    "Daniel Green" -> "DG".  "NightOwl" -> "NI".  "Anonymous", "", None -> "".

    An email address is not a name. Callers pass display_name, not email; an
    address that reaches here is treated as unusable rather than mined for
    letters.
    """
    text = str(name or "").strip()
    if not text or "@" in text or not _usable(text):
        return ""
    parts = [p for p in _SPLIT.split(text) if p]
    if not parts:
        return ""
    head = (parts[0][:1] + parts[1][:1]) if len(parts) >= 2 else parts[0][:2]
    letters = "".join(ch for ch in head if ch.isalnum())
    if not letters:
        letters = next((ch for ch in parts[0] if ch.isalnum()), "")
    return letters.upper()


def avatar_face(name: object) -> Markup:
    """What goes inside the circle: initials, or the neutral glyph."""
    initials = avatar_initials(name)
    return Markup(initials) if initials else GLYPH
