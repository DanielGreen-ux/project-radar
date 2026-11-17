#!/usr/bin/env python3
"""Phase 6 — export the core catalogue from the archived SQLite database.

Read-only. Produces a small, allowlisted JSON bundle for import into
PostgreSQL. No credentials, no users, no tokens, no reports, no submissions,
no analysis runs, no tool suggestions.

    python export_core_data.py --db project_radar.original-archive-20261030.db
    python export_core_data.py --db <archive> --include-details --include-notes

`--include-details` adds the 5 risk-indicator `detail` strings.
`--include-notes` adds the 2 source `notes` strings.
Both are excluded by default; review them locally before switching them on.
"""

import argparse
import datetime
import hashlib
import json
import os
import sqlite3
import sys

BUNDLE_VERSION = 1

CATEGORY_FIELDS = ["slug", "name", "description", "icon", "created_at", "updated_at"]

OPPORTUNITY_FIELDS = [
    "slug", "name", "description", "official_url", "how_it_works", "icon_url",
    "requirements", "reward_info", "status", "verification_status",
    "risk_score", "risk_level", "requires_deposit", "requires_kyc", "is_free",
    "date_discovered", "last_checked_at", "verified_at", "created_at", "updated_at",
]

RISK_FIELDS = ["code", "label", "severity", "source", "created_at"]
SOURCE_FIELDS = ["source_type", "url", "title", "is_verified", "last_checked_at", "created_at"]

EXCLUDED_TABLES = [
    "users", "account_tokens", "admin_users", "community_reports",
    "community_report_flags", "community_report_votes", "moderation_audit_events",
    "submissions", "analysis_runs", "tool_suggestions",
    "opportunity_discovery_candidates", "opportunity_intake_candidates",
]


def connect_ro(path):
    if not os.path.isfile(path):
        sys.exit(f"No such database: {path}")
    uri = f"file:{path}?mode=ro"
    return sqlite3.connect(uri, uri=True)


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def rows(conn, sql, params=()):
    conn.row_factory = sqlite3.Row
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def pick(row, fields):
    return {f: row.get(f) for f in fields}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", required=True)
    ap.add_argument("--out", default="core_import_bundle.json")
    ap.add_argument("--include-details", action="store_true")
    ap.add_argument("--include-notes", action="store_true")
    ap.add_argument("--categories-only", action="store_true",
                    help="omit all opportunities, risk indicators and sources from the bundle")
    args = ap.parse_args()

    conn = connect_ro(args.db)

    integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    if integrity != "ok":
        sys.exit(f"integrity_check reported {integrity!r} — refusing to export")

    categories = rows(conn, "SELECT * FROM categories ORDER BY slug")
    if args.categories_only:
        opportunities, risks, sources = [], [], []
    else:
        opportunities = rows(conn, "SELECT * FROM opportunities ORDER BY slug")
        risks = rows(conn, "SELECT * FROM risk_indicators ORDER BY opportunity_id, code")
        sources = rows(conn, "SELECT * FROM sources ORDER BY opportunity_id, source_type")

    cat_by_id = {c["id"]: c for c in categories}
    opp_by_id = {o["id"]: o for o in opportunities}

    out_categories = []
    for c in categories:
        rec = pick(c, CATEGORY_FIELDS)
        rec["slug"] = (rec["slug"] or "").strip().lower()
        out_categories.append(rec)

    out_opportunities = []
    uncategorised = 0
    for o in opportunities:
        rec = pick(o, OPPORTUNITY_FIELDS)
        rec["slug"] = (rec["slug"] or "").strip().lower()
        cat = cat_by_id.get(o.get("category_id"))
        rec["category_slug"] = (cat["slug"].strip().lower() if cat else None)
        if cat is None:
            uncategorised += 1
        rec["created_by_user_id"] = None          # users table is never exported
        out_opportunities.append(rec)

    out_risks, dropped_risks = [], 0
    details_omitted = 0
    for r in risks:
        opp = opp_by_id.get(r.get("opportunity_id"))
        if opp is None:
            dropped_risks += 1
            continue
        rec = pick(r, RISK_FIELDS)
        rec["opportunity_slug"] = (opp["slug"] or "").strip().lower()
        if args.include_details:
            rec["detail"] = r.get("detail")
        elif (r.get("detail") or "").strip():
            details_omitted += 1
        out_risks.append(rec)

    out_sources, dropped_sources = [], 0
    notes_omitted = 0
    for s in sources:
        if s.get("analysis_run_id") is not None:
            dropped_sources += 1
            continue
        opp = opp_by_id.get(s.get("opportunity_id"))
        if opp is None:
            dropped_sources += 1
            continue
        rec = pick(s, SOURCE_FIELDS)
        rec["opportunity_slug"] = (opp["slug"] or "").strip().lower()
        if args.include_notes:
            rec["notes"] = s.get("notes")
        elif (s.get("notes") or "").strip():
            notes_omitted += 1
        out_sources.append(rec)

    bundle = {
        "bundle_version": BUNDLE_VERSION,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "source_db": os.path.basename(args.db),
        "source_sha256": sha256(args.db),
        "scope": "categories_only" if args.categories_only else "core",
        "include_details": args.include_details,
        "include_notes": args.include_notes,
        "categories": out_categories,
        "opportunities": out_opportunities,
        "risk_indicators": out_risks,
        "sources": out_sources,
        "summary": {
            "categories": len(out_categories),
            "opportunities": len(out_opportunities),
            "risk_indicators": len(out_risks),
            "sources": len(out_sources),
            "opportunities_without_category": uncategorised,
            "risk_rows_without_included_opportunity": dropped_risks,
            "source_rows_without_included_opportunity_or_analysis_only": dropped_sources,
            "risk_details_omitted": details_omitted,
            "source_notes_omitted": notes_omitted,
        },
    }

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(bundle, fh, indent=2, sort_keys=False)
        fh.write("\n")

    s = bundle["summary"]
    print("Exported (read-only; nothing written to the archive)")
    print(f"  categories        : {s['categories']}")
    print(f"  opportunities     : {s['opportunities']}  (no category: {s['opportunities_without_category']})")
    print(f"  risk indicators   : {s['risk_indicators']}  (details omitted: {s['risk_details_omitted']})")
    print(f"  sources           : {s['sources']}  (notes omitted: {s['source_notes_omitted']})")
    if args.categories_only:
        print("  scope             : categories only — no opportunity, risk or source rows in this bundle")
    print(f"  never exported    : {', '.join(EXCLUDED_TABLES)}")
    print(f"\nBundle: {args.out}")
    if args.categories_only:
        print("Review it before importing: category slugs, names and descriptions, nothing else.")
    else:
        print("Review it before importing: it contains opportunity names, URLs and descriptions.")


if __name__ == "__main__":
    main()
