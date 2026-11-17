"""Admin-only failure detail for pages that would otherwise show a bare 500.

Only the generic intake approval route calls this today. The goal is to turn an
unexplained "Internal Server Error" into something the person who hit it can
copy back. It deliberately keeps to facts:

* the exception type and message;
* the wrapped driver error when SQLAlchemy hides it behind ``DBAPIError``;
* the failing statement, if there is one;
* the last frames of the traceback, with paths made repo-relative;
* the exception chain, so a re-raise is not mistaken for the original cause.

It never reads local variables, form fields, cookies, headers, or request
state, so nothing an operator typed into the page can appear in the output.
Credentials that are part of a message (a driver DSN, a ``password=`` pair) are
masked before the text is returned.
"""
from __future__ import annotations

import re
import traceback
from datetime import datetime, timezone
from pathlib import Path

MAX_FRAMES = 25

_REPO_ROOT = Path(__file__).resolve().parents[2]

_CREDENTIAL_IN_URL = re.compile(
    r"(?P<scheme>\b[a-zA-Z][a-zA-Z0-9+.\-]*://)(?P<user>[^:/@\s]+):(?P<secret>[^@/\s]+)@"
)
_CREDENTIAL_PAIR = re.compile(
    r"(?i)\b(?P<key>password|passwd|pwd|secret|token|api[_-]?key|private[_-]?key)"
    r"\s*(?P<sep>[=:]\s*)(?P<value>[^\s,;&\"']+)"
)

_MAX_MESSAGE = 2000


def _one_line(value: object, limit: int = _MAX_MESSAGE) -> str:
    text = " ".join(str(value).split())
    if len(text) > limit:
        text = text[: limit - 1] + "..."
    return text


def mask_credentials(text: str) -> str:
    """Remove obvious credentials so a pasted report is safe to share."""
    text = _CREDENTIAL_IN_URL.sub(
        lambda match: f"{match.group('scheme')}{match.group('user')}:***@", text
    )
    return _CREDENTIAL_PAIR.sub(
        lambda match: f"{match.group('key')}{match.group('sep')}***", text
    )


def _relative(filename: str) -> str:
    try:
        return str(Path(filename).resolve().relative_to(_REPO_ROOT))
    except (ValueError, OSError):
        return filename


def _chain(exc: BaseException) -> list[str]:
    seen: list[str] = []
    current: BaseException | None = exc
    while current is not None and len(seen) < 6:
        label = type(current).__qualname__
        if label not in seen:
            seen.append(label)
        current = current.__cause__ or current.__context__
    return seen


def format_failure(
    exc: BaseException,
    *,
    limit: int = MAX_FRAMES,
    now: datetime | None = None,
) -> str:
    """Return a plain-text report; safe to render into an admin-only page."""
    lines = [
        f"error type: {type(exc).__module__}.{type(exc).__qualname__}",
        f"error message: {mask_credentials(_one_line(exc))}",
    ]

    original = getattr(exc, "orig", None)
    if original is not None and original is not exc:
        lines.append(
            "driver error: "
            f"{type(original).__module__}.{type(original).__qualname__}: "
            f"{mask_credentials(_one_line(original))}"
        )

    statement = getattr(exc, "statement", None)
    if isinstance(statement, str) and statement.strip():
        lines.append(f"failing statement: {mask_credentials(_one_line(statement))}")

    frames = traceback.extract_tb(exc.__traceback__)
    if frames:
        lines.append(
            f"traceback (last {min(limit, len(frames))} of {len(frames)} frames):"
        )
        for frame in frames[-limit:]:
            lines.append(
                f'  File "{_relative(frame.filename)}", '
                f"line {frame.lineno}, in {frame.name}"
            )
            source = (frame.line or "").strip()
            if source:
                lines.append(f"    {mask_credentials(source)}")
    else:
        lines.append("traceback: (no frames attached to this exception)")

    chain = _chain(exc)
    if len(chain) > 1:
        lines.append("exception chain: " + " -> ".join(chain))

    stamp = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d %H:%M:%S UTC")
    lines.append(f"generated: {stamp}")
    return "\n".join(lines)
