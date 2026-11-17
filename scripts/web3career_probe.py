"""Fetch one page from the Web3.Career API and show what arrived. Nothing else.

This is the "queue-only" step: it reads, it prints, and it stops. It imports no
database module and writes no file except the one you name with --save-raw, so it
cannot publish, stage, or modify a listing.

    python -m scripts.web3career_probe --limit 5
    python -m scripts.web3career_probe --limit 5 --inspect
    python -m scripts.web3career_probe --limit 5 --save-raw payload.json

--inspect is for the first look at an unfamiliar response: it prints the shape of
the root array and, for the first few job objects, every key with its type and a
short preview. It names fields but never dumps a whole description.

--save-raw writes the parsed payload back out as JSON (no token is ever part of a
response body), so the mapping can be fixed and tested offline.

The `apply_url` column is printed exactly as the API sent it. If it ever shows a
parameter Radar added, that is a bug - this script never rewrites it.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.services.discovery.web3career_adapter import (  # noqa: E402
    MAX_RECORDS_PER_PAYLOAD,
    Web3CareerAdapterError,
    extract_job_records,
    normalize_payload,
    parse_json_payload,
)
from app.services.discovery.web3career_client import (  # noqa: E402
    API_MAX_LIMIT,
    TOKEN_ENV_VAR,
    Web3CareerClient,
    Web3CareerClientError,
    Web3CareerConfigurationError,
)

# Keys whose values are useful to see in full; everything else is summarised, so a
# long description cannot flood the console.
PREVIEW_KEYS = {
    "id", "job_id", "jobId", "title", "job_title", "company", "company_name",
    "url", "job_url", "web3career_url", "apply_url", "location", "date", "tags",
    "remote", "salary", "status", "type", "employment_type",
}
PREVIEW_CHARS = 110


def _preview(value: object) -> str:
    if isinstance(value, str):
        flat = " ".join(value.split())
        if len(flat) > PREVIEW_CHARS:
            return f"<str, {len(value)} chars> {flat[:PREVIEW_CHARS]}..."
        return repr(flat)
    if isinstance(value, (list, tuple)):
        head = ", ".join(_preview(item) for item in list(value)[:6])
        return f"<{type(value).__name__}, {len(value)} items> [{head}]"
    if isinstance(value, dict):
        return f"<dict, keys: {', '.join(sorted(value)[:8])}>"
    return repr(value)


def inspect_payload(payload: object) -> list[str]:
    lines: list[str] = []
    lines.append(f"root type: {type(payload).__name__}")
    if isinstance(payload, list):
        lines.append(f"root length: {len(payload)}")
        for index, item in enumerate(payload[:6]):
            detail = ""
            if isinstance(item, list):
                detail = f" ({len(item)} items, first type {type(item[0]).__name__ if item else 'empty'})"
            elif isinstance(item, str):
                detail = f" {item[:60]!r}"
            elif isinstance(item, dict):
                detail = f" keys: {', '.join(sorted(item)[:10])}"
            lines.append(f"  root[{index}]: {type(item).__name__}{detail}")
        if len(payload) > 6:
            lines.append(f"  ... {len(payload) - 6} more root entries")

    try:
        records = extract_job_records(payload)
    except Web3CareerAdapterError as exc:
        lines.append(f"could not locate a jobs array: {exc}")
        return lines

    lines.append(f"job records found: {len(records)}")
    for position, record in enumerate(records[:3], start=1):
        lines.append("")
        lines.append(f"record {position}: {len(record)} keys")
        for key in sorted(record):
            value = record[key]
            if key in PREVIEW_KEYS:
                lines.append(f"    {key:22s} = {_preview(value)}")
            else:
                kind = type(value).__name__
                size = f", {len(value)}" if isinstance(value, (str, list, dict)) else ""
                lines.append(f"    {key:22s} : <{kind}{size}>")
    return lines


def summarize(records, *, limit: int) -> list[str]:
    lines = [f"records: {len(records)} (requested limit {limit})"]
    for position, record in enumerate(records, start=1):
        title = (record.title or "(no title)").strip()
        source = record.source_url or "(no source url)"
        destination = record.destination_url or "(no apply url)"
        lines.append("")
        lines.append(f"[{position}] {title[:100]}")
        lines.append(f"    source      : {source}")
        lines.append(f"    apply_url   : {destination}")
        lines.append(f"    record id   : {record.source_record_id or '(none)'}")
        lines.append(f"    source status: {record.source_status or '(none)'}")
    return lines


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="One read-only Web3.Career fetch.")
    parser.add_argument(
        "--limit",
        type=int,
        default=5,
        help=f"records to request, 1..{API_MAX_LIMIT} and at most {MAX_RECORDS_PER_PAYLOAD}",
    )
    parser.add_argument("--tag", help="lowercase tag slug, e.g. solidity")
    parser.add_argument("--country", help="lowercase country slug, e.g. united-states")
    parser.add_argument("--remote", action="store_true", help="remote listings only")
    parser.add_argument(
        "--show-description",
        action="store_true",
        help="ask for the description body (detail views only; larger responses)",
    )
    parser.add_argument(
        "--payload-file",
        help="replay a saved JSON body instead of calling the API (no token needed)",
    )
    parser.add_argument(
        "--inspect",
        action="store_true",
        help="print the response shape and each job's field names instead of records",
    )
    parser.add_argument(
        "--save-raw",
        metavar="PATH",
        help="write the parsed payload to PATH as JSON for offline mapping work",
    )
    parser.add_argument("--timeout", type=float, default=20.0)
    args = parser.parse_args(argv)

    # ---- offline replay: no token, no network
    if args.payload_file:
        path = Path(args.payload_file)
        if not path.exists():
            print(f"No such file: {path}", file=sys.stderr)
            return 2
        try:
            payload = parse_json_payload(path.read_bytes())
        except Web3CareerAdapterError as exc:
            print(f"Could not read that payload: {exc}", file=sys.stderr)
            return 1
        print(f"offline replay of {path}")
        if args.inspect:
            for line in inspect_payload(payload):
                print(line)
            print("\nNothing was written. Nothing was published.")
            return 0
        try:
            records = normalize_payload(payload)
        except Web3CareerAdapterError as exc:
            print(f"Could not normalize that payload: {exc}", file=sys.stderr)
            print("\nRun with --inspect to see the field names it actually contains.", file=sys.stderr)
            return 1
        for line in summarize(records, limit=args.limit):
            print(line)
        print("\nNothing was written. Nothing was published.")
        return 0

    # ---- live fetch
    try:
        client = Web3CareerClient(timeout=args.timeout)
        result = client.fetch(
            limit=args.limit,
            tag=args.tag,
            country=args.country,
            remote=True if args.remote else None,
            show_description=args.show_description,
            use_cache=False,
            normalize=False,
        )
    except Web3CareerConfigurationError as exc:
        print(f"Configuration problem: {exc}", file=sys.stderr)
        if TOKEN_ENV_VAR in str(exc):
            print(
                "\nSet it for this window only, then re-run. Do not paste the value here or into "
                "any file inside the repo.",
                file=sys.stderr,
            )
        return 2
    except Web3CareerClientError as exc:
        print(f"Fetch failed: {exc}", file=sys.stderr)
        return 1

    print(f"url      : {result.url}")
    print(f"attempts : {result.attempts}   from_cache: {result.from_cache}")

    if args.save_raw:
        target = Path(args.save_raw)
        target.write_text(json.dumps(result.payload, indent=1), encoding="utf-8")
        print(f"saved    : {target}  ({target.stat().st_size} bytes, response body only)")

    if args.inspect:
        print()
        for line in inspect_payload(result.payload):
            print(line)
        print("\nNothing was written to the database. Nothing was published.")
        return 0

    if result.normalize_error:
        print(f"\nThe response arrived and parsed, but cannot be normalized: {result.normalize_error}")
        print("Nothing was staged. Run the same command with --inspect to see the real field names.")
        return 1

    print(f"records  : {len(result.records)}")
    for line in summarize(result.records, limit=args.limit):
        print(line)
    print("\nNothing was written to the database. Nothing was published.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
