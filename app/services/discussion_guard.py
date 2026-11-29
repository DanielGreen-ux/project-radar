"""What a discussion post may not contain, and whether it is held.

Two separate jobs, both cheap, both here so they can be tested without a
database or a request.

The link and contact rules exist because a discussion post is the easiest place
on Radar to move a conversation somewhere Radar cannot see it. "I got paid,
message me on WhatsApp" is a recruitment funnel with a friendly face. A post
about a listing almost never needs a URL, so the cost of refusing one is near
zero.
"""
from __future__ import annotations

import re

# Anything that points somewhere else.
_SCHEME_RE = re.compile(r"(?:https?://|www\.)\S+", re.IGNORECASE)

# Bare domains that do not bother with http://. Common endings only: a mention
# of Grants.gov or web3.career is a fact about the listing, not a funnel, and
# blocking those would reject legitimate posts.
_TLDS = ("com|net|org|ng|io|co|me|ly|info|biz|xyz|app|site|online|"
         "link|to|gg|tv|ru|cn|uk|de|us|in|uk|shop|store")
_DOMAIN_RE = re.compile(
    r"\b[a-z0-9][a-z0-9-]{0,62}\.(?:" + _TLDS + r")\b(?:/\S*)?", re.IGNORECASE)

_EMAIL_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]{2,}\b")

# Nine to fifteen digits, optionally broken up by spaces, dots, dashes or
# brackets. Amounts and dates fall under the threshold; a phone number does not.
_PHONE_RE = re.compile(r"\+?[\d][\d\s().-]{7,}[\d]")

HELD_POSTS_BEFORE_TRUSTED = 2

LINK_MESSAGE = (
    "Links, email addresses and phone numbers are not allowed in discussion "
    "posts. Describe what happened here instead: it helps the next person, and "
    "keeps the conversation somewhere Radar can see it."
)


def _digits(text: str) -> int:
    return sum(1 for ch in text if ch.isdigit())


def find_blocked_content(body: str) -> str | None:
    """Return a short label for what was refused, or None if the body is fine.

    Order matters only for the message the poster sees.
    """
    if _SCHEME_RE.search(body):
        return "a link"
    if _EMAIL_RE.search(body):
        return "an email address"
    if _DOMAIN_RE.search(body):
        return "a web address"
    for match in _PHONE_RE.finditer(body):
        if 9 <= _digits(match.group()) <= 15:
            return "a phone number"
    return None


def check_body(body: str) -> None:
    """Raise ValueError with a message fit to show the poster."""
    found = find_blocked_content(body)
    if found:
        raise ValueError(f"Your post appears to contain {found}. {LINK_MESSAGE}")


def should_hold(approved_post_count: int) -> bool:
    """Hold until the account has a little history, then never again."""
    return approved_post_count < HELD_POSTS_BEFORE_TRUSTED
