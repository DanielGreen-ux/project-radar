"""The single source of truth for what Radar is working on.

Edit this file to change the About page's update lists. Keeping it in one place
means the page and the menu indicator cannot disagree about whether something is
coming.

Two rules for this content:

  * ``RECENTLY_ADDED`` means shipped and usable today. Do not list anything there
    that is still being tested, or people will look for a feature that is not
    live and conclude the site is broken.
  * ``COMING_SOON`` is a promise made in public. Keep it short, keep it honest,
    and do not attach dates unless they are real.
"""

from __future__ import annotations

from dataclasses import dataclass

# Bump when the entries below change materially.
LAST_UPDATED = "5 November 2026"


@dataclass(frozen=True)
class Update:
    title: str
    detail: str
    status: str
    # Whether this item lights the small indicator beside About Radar in the
    # mobile menu. Use it for the one thing worth flagging, not for everything.
    highlight: bool = False


RECENTLY_ADDED: tuple[Update, ...] = (
    Update(
        title="Public mode",
        detail=(
            "Radar is open to everyone with no account: browse opportunities, use the "
            "Checker and the tools, and read community reports without signing in."
        ),
        status="Live",
    ),
    Update(
        title="Anonymous opportunity suggestions",
        detail=(
            "Anyone can propose an opportunity, with or without an account. Every "
            "suggestion is read by hand before it appears, and none are published "
            "automatically."
        ),
        status="Live",
    ),
    Update(
        title="Anonymous tool suggestions",
        detail=(
            "Tell Radar which tool would actually help you. Suggestions go into the "
            "same manual review queue as everything else."
        ),
        status="Live",
    ),
    Update(
        title="Community reports on listings",
        detail=(
            "People who have dealt with a listing can say what happened. Reports are "
            "moderated, and a report is a report — not proof on its own."
        ),
        status="Live",
    ),
    Update(
        title="A usable toolbox",
        detail=(
            "Link inspector, deadline and time-zone helper, earnings calculator, and a "
            "sensitive-information scanner for screenshots."
        ),
        status="Live",
    ),
)

COMING_SOON: tuple[Update, ...] = (
    Update(
        title="Accounts and sign-in",
        detail=(
            "Saving opportunities, following a listing, and keeping your own history "
            "requires an account. Building it also means building account recovery, "
            "which is why it is taking the time."
        ),
        status="In development",
    ),
    Update(
        title="Preview images on suggestions",
        detail=(
            "Attach a screenshot to an opportunity you suggest, so the listing shows "
            "what you are actually looking at. Every image is held privately until a "
            "person reviews it."
        ),
        status="In development",
        highlight=True,
    ),
    Update(
        title="Saved opportunities and alerts",
        detail=(
            "Keep the opportunities you care about in one place and find out when a "
            "deadline moves or a listing changes status."
        ),
        status="Planned",
    ),
    Update(
        title="Automated opportunity discovery",
        detail=(
            "Assisted collection of new listings from sources that allow it. Anything "
            "found this way still waits for a human before it appears."
        ),
        status="Planned",
    ),
)


def has_upcoming_update() -> bool:
    """True when at least one upcoming item is flagged for attention."""
    return any(item.highlight for item in COMING_SOON)
