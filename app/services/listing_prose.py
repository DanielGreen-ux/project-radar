"""Split a source description into readable prose and labelled facts.

Web3.Career appends structured metadata to the description text, one fact per
line, in the form:

    Company as listed by Web3.Career: CoinGecko
    Location as listed by Web3.Career: Singapore

Those lines are not prose. Showing them mid-paragraph makes a good description
look like a data dump, and they duplicate what the listing already knows. This
module lifts them out so the page can present them as a proper key-value block.

Anything that does not match the pattern is left exactly where it was: this is
a display helper, never a rewrite of the stored text.
"""
from __future__ import annotations

import re

# "Company as listed by Web3.Career: CoinGecko" and the same shape for other
# sources. Deliberately narrow: a label, the attribution phrase, a colon, value.
_LISTED_FACT_RE = re.compile(
    r"^(?P<label>[A-Z][A-Za-z /'-]{1,40}?)\s+as listed by\s+(?P<source>[^:]{2,60}):\s*(?P<value>.{1,200})$"
)

_FIELD_LABELS = {
    "company": "Company",
    "location": "Location",
    "remote status": "Remote",
    "employment type": "Employment type",
    "compensation": "Compensation",
    "salary": "Compensation",
    "posting date": "Posted",
    "employer website": "Employer site",
}


def split_description_facts(description: str | None) -> tuple[str, list[tuple[str, str]]]:
    """Return (prose, facts).

    ``facts`` is an ordered list of (label, value). The prose is the original
    text with the recognised fact lines removed and trailing blank lines
    trimmed. If nothing matches, the description is returned unchanged and
    ``facts`` is empty.
    """
    if not description:
        return description or "", []

    lines = description.splitlines()
    kept: list[str] = []
    facts: list[tuple[str, str]] = []
    seen_labels: set[str] = set()

    for line in lines:
        match = _LISTED_FACT_RE.match(line.strip())
        if match:
            raw_label = match.group("label").strip().lower()
            label = _FIELD_LABELS.get(raw_label, match.group("label").strip())
            value = match.group("value").strip()
            if value and label not in seen_labels:
                seen_labels.add(label)
                facts.append((label, value))
                continue
        kept.append(line)

    prose = "\n".join(kept).strip()
    # Collapse the gap left where the block was removed.
    prose = re.sub(r"\n{3,}", "\n\n", prose)
    return prose, facts


__all__ = ["split_description_facts"]
