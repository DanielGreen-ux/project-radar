#!/usr/bin/env python3
"""One-shot backfill: assign a handle to every ACTIVE account that lacks one.

    .venv312\\Scripts\\python.exe backfill_handles.py            # dry run (default): prints assignments, writes nothing
    .venv312\\Scripts\\python.exe backfill_handles.py --apply    # assigns + commits

Safe to re-run: only accounts with an empty handle are considered, and each one
gets a unique, validated handle (app/services/handle_generate.py — name slug,
email local-part fallback, -2/-3... on collision, reserved words refused).

IMPORTANT: this uses whatever DATABASE_URL your local environment (.env)
points at. If that is the live database, --apply writes to it. Run the dry
run first and eyeball the list before applying.
"""
from __future__ import annotations

import argparse
import asyncio

from sqlalchemy import select, or_

from app.database import async_session
from app.models import User


async def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true", help="write changes (default: dry run)")
    args = parser.parse_args()

    from app.services.handle_generate import generate_handle

    async with async_session() as session:
        rows = (
            await session.execute(
                select(User)
                .where(User.is_active.is_(True))
                .where(or_(User.handle.is_(None), User.handle == ""))
                .order_by(User.created_at.asc())
            )
        ).scalars().all()

        if not rows:
            print("No active account is missing a handle. Nothing to do.")
            return

        print(f"{len(rows)} active account(s) without a handle:\n")
        assignments = []
        used: set[str] = set()
        for user in rows:
            handle = await generate_handle(
                session,
                display_name=user.display_name,
                email=user.email,
                model=User,
                exclude_id=user.id,
                extra_taken=used,
            )
            used.add(handle)
            assignments.append((user, handle))
            print(f"    #{user.id:<5} {user.email:<45} -> @{handle}")

        if not args.apply:
            print("\nDry run — nothing written. Re-run with --apply to assign these handles.")
            return

        for user, handle in assignments:
            user.handle = handle
        await session.commit()
        print(f"\nAssigned {len(assignments)} handle(s). They now appear in /people.")


if __name__ == "__main__":
    asyncio.run(main())
