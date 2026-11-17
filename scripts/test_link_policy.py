"""Link policy: tiered links on opportunity pages, with the Web3.Career exception.

Rule (agreed 7 Nov 2026, amended after Web3.Career's emailed terms):

* SOURCE links (where the listing came from) are followed — sources such as
  Web3.Career, RemoteOK and Remotive require attribution traffic as a condition
  of API access.
* DESTINATION links (the opportunity's own apply URL) are `nofollow`, because
  Radar has not vetted them — EXCEPT where a source's published terms require a
  followed `apply_url`. Web3.Career does: "Link back to web3.career using
  apply_url (with rel follow, without nofollow) ... Failure to do so may result
  in suspended access." That exception is scoped in app/services/link_policy.py
  and marked in the markup with data-follow-required="true".

Static checks only: no database, no network.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.link_policy import (  # noqa: E402
    DESTINATION_REL,
    DESTINATION_REL_FOLLOWED,
    FOLLOW_REQUIRED_DESTINATION_HOSTS,
    SOURCE_REL,
    destination_rel,
    source_requires_followed_destination,
)

TEMPLATE_GLOBS = ("app/templates/opportunities/*.html", "app/templates/*.html")
ANCHOR = re.compile(r"<a\b[^>]*>", re.IGNORECASE | re.DOTALL)


def _attr(tag: str, name: str) -> str | None:
    match = re.search(rf'{name}\s*=\s*"([^"]*)"', tag, re.IGNORECASE)
    return match.group(1) if match else None


def iter_anchors():
    for pattern in TEMPLATE_GLOBS:
        for path in sorted(ROOT.glob(pattern)):
            text = path.read_text(encoding="utf-8", errors="replace")
            for tag in ANCHOR.findall(text):
                yield path, tag, text


def check_templates() -> list[str]:
    failures: list[str] = []
    counts = {"source": 0, "destination": 0, "conditional_destination": 0}

    for path, tag, _text in iter_anchors():
        role = _attr(tag, "data-link-role")
        if role not in {"source", "destination"}:
            continue
        counts[role] += 1
        rel = (_attr(tag, "rel") or "").lower()
        where = f"{path.relative_to(ROOT)}: {(_attr(tag, 'href') or '')[:60]}"

        if role == "source":
            if "nofollow" in rel:
                failures.append(f"source link must be followed but has nofollow — {where}")
            if "noopener" not in rel or "noreferrer" not in rel:
                failures.append(f"source link missing noopener/noreferrer — {where}")
            continue

        # destination link: allowed to be conditional, but must default to nofollow
        if "destination_rel" in rel:
            counts["conditional_destination"] += 1
            if 'data-follow-required="true"' not in tag:
                failures.append(f"conditional destination link is not marked follow-required — {where}")
        elif "nofollow" not in rel:
            failures.append(f"destination link must be nofollow — {where}")
        if "noopener" not in rel:
            failures.append(f"destination link is missing noopener — {where}")

    if counts["source"] == 0:
        failures.append('no data-link-role="source" link found')
    if counts["destination"] == 0:
        failures.append('no data-link-role="destination" link found')
    return failures


def check_policy_functions() -> list[str]:
    failures: list[str] = []

    if "nofollow" not in DESTINATION_REL:
        failures.append("DESTINATION_REL must contain nofollow")
    if "nofollow" in DESTINATION_REL_FOLLOWED:
        failures.append("DESTINATION_REL_FOLLOWED must not contain nofollow")
    if "nofollow" in SOURCE_REL:
        failures.append("SOURCE_REL must not contain nofollow")

    if destination_rel(follow_required=False) != DESTINATION_REL:
        failures.append("destination_rel(False) must return the nofollow variant")
    if destination_rel(follow_required=True) != DESTINATION_REL_FOLLOWED:
        failures.append("destination_rel(True) must return the followed variant")

    if not source_requires_followed_destination(["https://web3.career/job/1"]):
        failures.append("web3.career must require a followed apply link")
    if not source_requires_followed_destination(["https://WWW.Web3.Career/job/1"]):
        failures.append("host matching must be case-insensitive")
    for permissive in ("https://www.grants.gov/x", "https://example.com/x", None, ""):
        if source_requires_followed_destination([permissive]):
            failures.append(f"{permissive!r} must not require a followed apply link")

    if FOLLOW_REQUIRED_DESTINATION_HOSTS != frozenset({"web3.career", "www.web3.career"}):
        failures.append("the follow-required host list changed — confirm the terms before widening it")
    return failures


def main() -> int:
    failures = check_templates() + check_policy_functions()
    if failures:
        for failure in failures:
            print(f"FAIL: {failure}", file=sys.stderr)
        return 1
    print(
        "PASS: link policy holds — source links followed; destination links nofollow "
        "except the Web3.Career apply_url exception, which is scoped and marked."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
