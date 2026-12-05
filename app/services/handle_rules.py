"""One rule for a handle, in one place.

Both forms in this app wrote a handle and they did not agree. /account/profile
was taught not to clear one with an empty field; /people/me/edit still did,
unconditionally. A handle that disappears after a save is not a session problem
and never was.

    empty      -> the handle is left exactly as it is
    unchanged  -> left alone, and nothing is stamped
    changed    -> validated, checked for uniqueness, saved
    removed    -> only by an explicit act, never by a blank text box

There is no cooldown. It was a design note about shared links; it is removed at
the owner's instruction now that the site is live, and handle_set_at is no
longer written by anything.
"""
from __future__ import annotations

from sqlalchemy import func, select

HANDLE_RE = r"^[a-z0-9_-]{3,30}$"


def desired_handle(submitted, current) -> str:
    """The handle this save wants, in the form the column stores.

    An empty submission means "leave it", never "remove it". That single
    sentence is the whole reason the handle used to vanish.
    """
    value = (submitted or "").strip().lower()
    return value or (current or "")


async def handle_is_taken(session, model, value: str, my_id=None) -> bool:
    """Somebody else already holds this handle, case-insensitively."""
    query = select(model.id).where(func.lower(model.handle) == value)
    if my_id is not None:
        query = query.where(model.id != my_id)
    return (await session.execute(query)).scalars().first() is not None


def handle_is_a_change(submitted, current) -> bool:
    """True only when the stored value would actually move."""
    return bool((submitted or "").strip().lower()) and \
        (submitted or "").strip().lower() != (current or "")
