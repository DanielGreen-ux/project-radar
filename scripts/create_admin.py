"""
Interactive admin creation. Run: python -m scripts.create_admin
If the username exists, updates the password.
"""
import asyncio
import getpass

from sqlmodel import select

from app.database import async_session, init_db
from app.models import AdminUser
from app.services.auth import hash_password


async def main() -> None:
    await init_db()

    print("\n=== Radar Console — Admin Account ===")
    username = input("Username: ").strip()
    if not username:
        print("Username cannot be empty.")
        return

    password = getpass.getpass("Password: ")
    if len(password) < 8:
        print("Password must be at least 8 characters.")
        return

    confirm = getpass.getpass("Confirm password: ")
    if password != confirm:
        print("Passwords do not match.")
        return

    async with async_session() as session:
        result = await session.execute(
            select(AdminUser).where(AdminUser.username == username)
        )
        existing = result.scalars().first()

        if existing:
            existing.password_hash = hash_password(password)
            existing.is_active = True
            session.add(existing)
            await session.commit()
            print(f"\n✓ Password updated for '{username}'.")
        else:
            admin = AdminUser(
                username=username,
                password_hash=hash_password(password),
                is_active=True,
            )
            session.add(admin)
            await session.commit()
            print(f"\n✓ Admin '{username}' created.")


if __name__ == "__main__":
    asyncio.run(main())