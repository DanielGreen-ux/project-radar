"""Point the submission-attachments migration at the branch's current head.

The migration file was written outside the branch that contains every other
migration, so its parent revision cannot be known in advance. This helper reads
the migration files directly — no database connection, no Alembic revision map,
because the placeholder parent would break that map before it could be fixed —
and rewrites the one line that matters.

Run from the repository root:

    python -m scripts.set_attachment_migration_parent

It prints the head it found and refuses to continue if there is more than one
head, because a branched history needs a human decision.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

MIGRATION = Path("alembic/versions/9f2c7a41d6b3_add_submission_attachments.py")
VERSIONS_DIR = Path("alembic/versions")
REVISION_ID = "9f2c7a41d6b3"
PLACEHOLDER = '"__SET_ME__"'

REVISION_RE = re.compile(r"^revision(?:\s*:\s*[^=]+)?\s*=\s*[\"']([^\"']+)[\"']", re.M)
DOWN_REVISION_RE = re.compile(
    r"^down_revision(?:\s*:\s*[^=]+)?\s*=\s*(.+?)$", re.M
)
QUOTED_RE = re.compile(r"[\"']([0-9a-zA-Z_]+)[\"']")


def scan_history() -> tuple[dict[str, str], set[str]]:
    """Return {revision: filename} and the set of parents, excluding our file."""
    revisions: dict[str, str] = {}
    parents: set[str] = set()

    for path in sorted(VERSIONS_DIR.glob("*.py")):
        if path.name.startswith(f"{REVISION_ID}_"):
            continue
        text = path.read_text(encoding="utf-8", errors="ignore")
        revision_match = REVISION_RE.search(text)
        if not revision_match:
            continue
        revisions[revision_match.group(1)] = path.name

        down_match = DOWN_REVISION_RE.search(text)
        if not down_match:
            continue
        raw = down_match.group(1).strip()
        if raw.startswith(("None", "'None'", '"None"')):
            continue
        # down_revision may be a single id or a tuple/list of ids.
        parents.update(QUOTED_RE.findall(raw))

    return revisions, parents


def main() -> int:
    if not MIGRATION.exists():
        print(f"Migration file not found: {MIGRATION}", file=sys.stderr)
        return 1

    revisions, parents = scan_history()
    if not revisions:
        print(f"No other migrations found in {VERSIONS_DIR}.", file=sys.stderr)
        return 1

    heads = sorted(revision for revision in revisions if revision not in parents)

    if len(heads) > 1:
        print(
            "More than one head exists, so the parent is ambiguous:\n  "
            + "\n  ".join(heads)
            + "\nDecide the order yourself and edit down_revision by hand.",
            file=sys.stderr,
        )
        return 1
    if not heads:
        print("No head found; the migration history looks circular.", file=sys.stderr)
        return 1

    head = heads[0]
    text = MIGRATION.read_text(encoding="utf-8")

    if f'down_revision: Union[str, None] = "{head}"' in text:
        print(f"Already set: down_revision = {head} (in {revisions[head]}). Nothing to do.")
        return 0

    if PLACEHOLDER not in text:
        print(
            "The placeholder is missing; the file was probably already edited. "
            "Check down_revision by hand.",
            file=sys.stderr,
        )
        return 1

    text = text.replace(
        f"down_revision: Union[str, None] = {PLACEHOLDER}",
        f'down_revision: Union[str, None] = "{head}"',
        1,
    )
    text = text.replace(
        "``down_revision`` is intentionally a placeholder.",
        "``down_revision`` was a placeholder, now set to the branch head.",
        1,
    )
    MIGRATION.write_text(text, encoding="utf-8")

    print(f"Head found: {head} ({revisions[head]})")
    print(f"down_revision set to {head}")
    print("Next: python -m alembic upgrade head")
    return 0


if __name__ == "__main__":
    sys.exit(main())
