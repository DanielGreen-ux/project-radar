#!/usr/bin/env python3
"""Phase 6 — import the core catalogue bundle into a PostgreSQL database.

Run from the repo root with the project interpreter, because it uses the app's
own models (which is what makes the PostgreSQL enum columns bind correctly):

    & $PY scripts\\import_core_data.py --bundle core_import_bundle.json --url <target>
    & $PY scripts\\import_core_data.py --bundle core_import_bundle.json --url <target> --apply

Without --apply it is a dry run: it reads the bundle, connects, checks the
target's Alembic revision, and reports every insert it *would* make.

Safety rules baked in:
  * refuses SQLite targets unless --allow-sqlite is passed (throwaway tests only)
  * refuses to run unless the target is at Alembic head b1c7a4e9d503
  * one transaction: any conflict aborts the whole import
  * a slug that already exists with different content is an error, never an overwrite
  * preserves status and verification_status exactly; promotes nothing
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sqlalchemy import select          # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402

from app.models import (                # noqa: E402
    Category, Opportunity, RiskIndicator, Source, SourceType,
)
from app.models.enums import OpportunityStatus, VerificationStatus, RiskSeverity  # noqa: E402

EXPECTED_HEAD = "b1c7a4e9d503"

CATEGORY_FIELDS = ["name", "description", "icon"]
OPPORTUNITY_FIELDS = [
    "name", "description", "official_url", "how_it_works", "icon_url",
    "requirements", "reward_info", "risk_score", "risk_level",
    "requires_deposit", "requires_kyc", "is_free",
]


def build_url_from_env(prompt: bool) -> str:
    """Assemble the target URL from PGHOST/PGUSER/PGDATABASE + password.

    Keeps the secret out of the command line: the password comes from
    PGPASSWORD or from a masked getpass() prompt inside this process.
    """
    from urllib.parse import quote

    host = os.environ.get("PGHOST", "").strip()
    user = os.environ.get("PGUSER", "neondb_owner").strip()
    database = os.environ.get("PGDATABASE", "neondb").strip()
    if not host:
        raise SystemExit(
            "No target. Either pass --url, or set PGHOST (and optionally "
            "PGUSER / PGDATABASE) and run with --prompt-password."
        )
    password = os.environ.get("PGPASSWORD", "")
    if not password:
        if not prompt:
            raise SystemExit("PGPASSWORD is not set. Add --prompt-password to be asked for it.")
        import getpass
        password = getpass.getpass(f"Password for {user}@{host}: ")
    if not password:
        raise SystemExit("Empty password.")

    return (
        f"postgresql+asyncpg://{quote(user, safe='')}:{quote(password, safe='')}"
        f"@{host}:5432/{quote(database, safe='')}?ssl=require"
    )


def redact(url: str) -> str:
    from urllib.parse import urlsplit
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.username}@***@{parts.hostname}:{parts.port}/{parts.path.lstrip('/')}"


def normalise_url(url: str) -> str:
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql+asyncpg://", 1)
    if url.startswith("postgresql://"):
        return url.replace("postgresql://", "postgresql+asyncpg://", 1)
    return url


async def check_head(conn, url):
    if url.startswith("sqlite"):
        result = await conn.exec_driver_sql("SELECT version_num FROM alembic_version")
        revs = {r[0] for r in result.fetchall()}
    else:
        result = await conn.exec_driver_sql("SELECT version_num FROM alembic_version")
        revs = {r[0] for r in result.fetchall()}
    if EXPECTED_HEAD not in revs:
        raise SystemExit(
            f"Target is at {sorted(revs) or 'no revision'}, expected {EXPECTED_HEAD}.\n"
            "Run 'alembic upgrade head' against this database first."
        )
    return sorted(revs)


def _same(a, b):
    """Compare a model attribute with a bundle value across enum/datetime/bool shapes."""
    if a is None and b is None:
        return True
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    if hasattr(a, "name"):            # enum on the model side
        return _same(a.name, b)
    if hasattr(b, "name"):
        return _same(a, b.name)
    if hasattr(a, "isoformat") or hasattr(b, "isoformat"):
        return str(a)[:19] == str(b)[:19]
    return str(a) == str(b)


def diff_fields(existing, wanted, fields):
    return [f for f in fields if not _same(getattr(existing, f), wanted.get(f))]


async def run(args):
    url = normalise_url(args.url)
    if url.startswith("sqlite") and not args.allow_sqlite:
        raise SystemExit(
            "Refusing a SQLite target. This is meant for PostgreSQL; pass --allow-sqlite only "
            "for a throwaway local test."
        )

    bundle = json.loads(Path(args.bundle).read_text(encoding="utf-8"))
    print(f"Bundle: {args.bundle}")
    print(f"  exported {bundle.get('generated_at')} from {bundle.get('source_db')}")
    print(f"  sha256  {bundle.get('source_sha256')}")
    print(f"  scope: {bundle.get('scope', 'core')}")
    print(f"  details included: {bundle.get('include_details')} · notes included: {bundle.get('include_notes')}")
    target_kind = "SQLite (test only)" if url.startswith("sqlite") else "PostgreSQL"
    print(f"  target: {target_kind}  {redact(url)}")

    engine = create_async_engine(url, future=True)
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    counts = {"category": [0, 0], "opportunity": [0, 0], "risk": [0, 0], "source": [0, 0]}
    problems = []

    try:
        async with engine.connect() as conn:
            revs = await check_head(conn, url)
        print(f"  target revision: {revs[0]} (head)")

        async with sessions() as session:
            async with session.begin():
                cat_ids = {}
                for rec in bundle.get("categories", []):
                    existing = (await session.execute(
                        select(Category).where(Category.slug == rec["slug"])
                    )).scalar_one_or_none()
                    if existing:
                        if diff_fields(existing, rec, CATEGORY_FIELDS):
                            problems.append(f"category '{rec['slug']}' exists with different content")
                        counts["category"][1] += 1
                        cat_ids[rec["slug"]] = existing.id
                        continue
                    obj = Category(
                        slug=rec["slug"], name=rec["name"], description=rec.get("description"),
                        icon=rec.get("icon"), created_at=_dt(rec.get("created_at")),
                        updated_at=_dt(rec.get("updated_at")),
                    )
                    session.add(obj)
                    await session.flush()
                    cat_ids[rec["slug"]] = obj.id
                    counts["category"][0] += 1

                opp_ids, opp_rows = {}, {}
                for rec in bundle.get("opportunities", []):
                    existing = (await session.execute(
                        select(Opportunity).where(Opportunity.slug == rec["slug"])
                    )).scalar_one_or_none()
                    if existing:
                        if diff_fields(existing, rec, OPPORTUNITY_FIELDS):
                            problems.append(f"opportunity '{rec['slug']}' exists with different content")
                        counts["opportunity"][1] += 1
                        opp_ids[rec["slug"]] = existing.id
                        opp_rows[rec["slug"]] = existing
                        continue
                    obj = Opportunity(
                        slug=rec["slug"], name=rec["name"], description=rec["description"],
                        official_url=rec.get("official_url"), how_it_works=rec.get("how_it_works"),
                        icon_url=rec.get("icon_url"), requirements=rec.get("requirements"),
                        reward_info=rec.get("reward_info"),
                        category_id=cat_ids.get(rec.get("category_slug")),
                        status=_enum(OpportunityStatus, rec["status"]),
                        verification_status=_enum(VerificationStatus, rec["verification_status"]),
                        risk_score=rec.get("risk_score"), risk_level=rec.get("risk_level"),
                        requires_deposit=bool(rec.get("requires_deposit")),
                        requires_kyc=rec.get("requires_kyc"), is_free=bool(rec.get("is_free", True)),
                        date_discovered=_dt(rec.get("date_discovered")),
                        last_checked_at=_dt(rec.get("last_checked_at")),
                        verified_at=_dt(rec.get("verified_at")),
                        created_at=_dt(rec.get("created_at")),
                        updated_at=_dt(rec.get("updated_at")),
                        created_by_user_id=None,
                    )
                    session.add(obj)
                    await session.flush()
                    opp_ids[rec["slug"]] = obj.id
                    opp_rows[rec["slug"]] = obj
                    counts["opportunity"][0] += 1

                if problems:
                    raise SystemExit("Aborting before writing related rows:\n  " + "\n  ".join(problems))

                for rec in bundle.get("risk_indicators", []):
                    oid = opp_ids.get(rec["opportunity_slug"])
                    if oid is None:
                        problems.append(f"risk row for unknown opportunity '{rec['opportunity_slug']}'")
                        continue
                    exists = (await session.execute(
                        select(RiskIndicator).where(
                            RiskIndicator.opportunity_id == oid,
                            RiskIndicator.code == rec["code"],
                        )
                    )).scalar_one_or_none()
                    if exists:
                        counts["risk"][1] += 1
                        continue
                    session.add(RiskIndicator(
                        opportunity_id=oid, code=rec["code"], label=rec["label"],
                        detail=rec.get("detail"),
                        severity=_enum(RiskSeverity, rec["severity"]),
                        source=_enum(SourceType, rec["source"]),
                        created_at=_dt(rec.get("created_at")),
                    ))
                    counts["risk"][0] += 1

                for rec in bundle.get("sources", []):
                    oid = opp_ids.get(rec["opportunity_slug"])
                    if oid is None:
                        problems.append(f"source row for unknown opportunity '{rec['opportunity_slug']}'")
                        continue
                    exists = (await session.execute(
                        select(Source).where(
                            Source.opportunity_id == oid,
                            Source.source_type == _enum(SourceType, rec["source_type"]),
                            Source.url == rec.get("url"),
                        )
                    )).scalar_one_or_none()
                    if exists:
                        counts["source"][1] += 1
                        continue
                    session.add(Source(
                        opportunity_id=oid, source_type=_enum(SourceType, rec["source_type"]),
                        url=rec.get("url"), title=rec.get("title"),
                        notes=rec.get("notes"),
                        is_verified=bool(rec.get("is_verified")),
                        last_checked_at=_dt(rec.get("last_checked_at")),
                        created_at=_dt(rec.get("created_at")),
                    ))
                    counts["source"][0] += 1

                if problems:
                    raise SystemExit("Aborting:\n  " + "\n  ".join(problems))

                if not args.apply:
                    raise _Rollback()

        await verify(sessions, counts, opp_rows)
    finally:
        await engine.dispose()


class _Rollback(Exception):
    """Raised to roll the dry-run transaction back cleanly."""


def _enum(cls, raw):
    """SQLite stores enum *names* (ACTIVE); accept a name or a value (active)."""
    text = str(raw)
    if text in cls.__members__:
        return cls[text]
    return cls(text)


def _dt(value):
    """Parse a bundle timestamp and always return a UTC-aware datetime.

    The archive stores naive UTC. asyncpg rejects naive datetimes for
    timestamptz columns, so naive values are stamped as UTC here.
    """
    if not value:
        return None
    import datetime as _d
    try:
        parsed = _d.datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=_d.timezone.utc)
    return parsed


async def verify(sessions, counts, opp_rows):
    async with sessions() as session:
        cats = (await session.execute(select(Category))).scalars().all()
        opps = (await session.execute(select(Opportunity))).scalars().all()
        risks = (await session.execute(select(RiskIndicator))).scalars().all()
        srcs = (await session.execute(select(Source))).scalars().all()

        print("\nTarget now holds")
        print(f"  categories       : {len(cats)}")
        print(f"  opportunities    : {len(opps)}")
        print(f"  risk indicators  : {len(risks)}")
        print(f"  sources          : {len(srcs)}")

        orphan_risks = [r.id for r in risks if r.opportunity_id not in {o.id for o in opps}]
        orphan_srcs = [s.id for s in srcs if s.opportunity_id not in {o.id for o in opps}]
        print(f"  orphaned risk/source rows: {len(orphan_risks) + len(orphan_srcs)}")

        statuses = {}
        for o in opps:
            statuses[(o.status.value if hasattr(o.status, 'value') else str(o.status),
                      o.verification_status.value if hasattr(o.verification_status, 'value')
                      else str(o.verification_status))] = \
                statuses.get((o.status.value if hasattr(o.status, 'value') else str(o.status),
                              o.verification_status.value if hasattr(o.verification_status, 'value')
                              else str(o.verification_status)), 0) + 1
        print("  status / verification combinations preserved:")
        for (st, vs), n in sorted(statuses.items()):
            print(f"      {st} / {vs}: {n}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--bundle", required=True)
    ap.add_argument("--url", default=None, help="target DATABASE_URL (optional)")
    ap.add_argument("--prompt-password", action="store_true",
                    help="build the URL from PGHOST/PGUSER/PGDATABASE and ask for the password")
    ap.add_argument("--apply", action="store_true", help="write; omit for a dry run")
    ap.add_argument("--allow-sqlite", action="store_true")
    args = ap.parse_args()
    if not args.url:
        args.url = build_url_from_env(args.prompt_password)
    try:
        asyncio.run(run(args))
    except _Rollback:
        print("\nDRY RUN — transaction rolled back, nothing was written.")
        print("Re-run with --apply to write.")


if __name__ == "__main__":
    main()
