"""
Seed the Radar database with the initial category list.
Run: python -m scripts.seed
"""
import asyncio
from sqlmodel import select

from app.database import async_session, init_db
from app.models import Category


CATEGORIES = [
    ("Airdrop", "airdrop", "🎁", "Token and NFT airdrops from crypto projects."),
    ("Crypto", "crypto", "₿", "Crypto-related earning and staking opportunities."),
    ("Referral", "referral", "🔗", "Programs that reward referrals."),
    ("Jobs", "jobs", "💼", "Full-time, part-time, and contract remote roles."),
    ("Freelance", "freelance", "🧑‍💻", "Freelance marketplaces and gigs."),
    ("Giveaway", "giveaway", "🎉", "Giveaways and contests."),
    ("Web3", "web3", "🌐", "Web3 platforms, DAOs, and protocols."),
    ("Course", "course", "📚", "Free or paid courses and learning opportunities."),
    ("Grant", "grant", "🏆", "Grants, bounties, and funding programs."),
    ("Other", "other", "📌", "Other online opportunities."),
]


async def main() -> None:
    await init_db()
    async with async_session() as session:
        for name, slug, icon, description in CATEGORIES:
            result = await session.execute(select(Category).where(Category.slug == slug))
            existing = result.scalars().first()
            if existing:
                print(f"↷ Skipped (exists): {name}")
                continue
            session.add(
                Category(name=name, slug=slug, icon=icon, description=description)
            )
            print(f"✓ Added: {name}")
        await session.commit()
    print("Done.")


if __name__ == "__main__":
    asyncio.run(main())