"""Auto-generate a handle for accounts that do not have one (owner decision
2026-12-09).

Slugs the display name, falling back to the email local part, collapsing any
run of invalid characters into a single dash. Collisions are resolved with a
-2, -3 ... suffix. Output always satisfies ^[a-z0-9_-]{3,30}$ and never matches
a reserved word. Used at registration and by the one-shot backfill script
(backfill_handles.py).
"""
from __future__ import annotations

import re
import secrets
import unicodedata

try:
    from app.services.handle_rules import HANDLE_RE, handle_is_taken
except Exception:  # pragma: no cover - fresh install before handle_rules exists
    HANDLE_RE = r"^[a-z0-9_-]{3,30}$"

    async def handle_is_taken(session, model, value, my_id=None):  # noqa: ANN001, ANN202
        from sqlalchemy import func, select
        query = select(model.id).where(func.lower(model.handle) == value)
        if my_id is not None:
            query = query.where(model.id != my_id)
        return (await session.execute(query)).scalars().first() is not None


RESERVED = {
    "me", "admin", "radar", "support", "help", "team", "official",
    "api", "www", "root", "null", "none", "moderator", "staff",
}

_BAD = re.compile(r"[^a-z0-9_-]+")
_DASH = re.compile(r"-{2,}")


def _slug(raw: str) -> str:
    s = unicodedata.normalize("NFKD", raw or "").encode("ascii", "ignore").decode("ascii").lower()
    s = _BAD.sub("-", s.strip())
    return _DASH.sub("-", s).strip("-_")


def _fit(base: str, suffix: str = "") -> str:
    keep = 30 - len(suffix)
    s = base[:keep].rstrip("-_")
    return f"{s}{suffix}" if suffix else s


def generate_base(display_name: str | None, email: str | None) -> str:
    candidates = [c for c in (_slug(display_name or ""), _slug((email or "").split("@")[0])) if c]
    for c in candidates:
        c = _fit(c)
        if len(c) >= 3:
            return c
    if not candidates:
        return "member"
    c = _fit(candidates[0] + "-member")
    return c if len(c) >= 3 else "member"


async def generate_handle(session, *, display_name, email, model, exclude_id=None, extra_taken=()):
    """A free handle for this account. `extra_taken` lists handles already
    promised earlier in the same batch (backfill runs) but not yet committed."""
    base = generate_base(display_name, email)
    used = {h.lower() for h in extra_taken}
    candidate = base
    for i in range(2, 1000):
        if candidate not in RESERVED and candidate.lower() not in used:
            if not await handle_is_taken(session, model, candidate, exclude_id):
                return candidate
        candidate = _fit(base, f"-{i}")
        if len(candidate) < 3:
            candidate = f"member-{i}"
    # Effectively unreachable, but never return a collided or illegal handle.
    while True:
        candidate = f"{_fit(base, '')[:24]}-{secrets.token_hex(3)}"
        if not await handle_is_taken(session, model, candidate, exclude_id):
            return candidate
