"""
Temporary demo seeder for Phase 3A testing.
Run: python -m scripts.seed_demo_opportunities
Delete or ignore once real opportunities exist.
"""
import asyncio
from sqlmodel import select

from app.database import async_session, init_db
from app.models import Opportunity, Category, OpportunityStatus, VerificationStatus


DEMO_OPPORTUNITIES = [
    {
        "name": "Binance Referral Program",
        "slug": "binance-referral-program",
        "description": "Earn up to 40% commission from referrals on Binance.",
        "official_url": "https://www.binance.com/referral",
        "how_it_works": "Share your referral link; earn a percentage of trading fees from referred users.",
        "requirements": "Binance account required. KYC may be needed.",
        "reward_info": "Up to 40% commission from referrals.",
        "category_slug": "referral",
        "status": OpportunityStatus.ACTIVE,
        "verification_status": VerificationStatus.PARTIALLY_VERIFIED,
        "is_free": True,
        "requires_deposit": False,
    },
    {
        "name": "LayerZero Airdrop",
        "slug": "layerzero-airdrop",
        "description": "Complete simple tasks and earn potential airdrop rewards.",
        "official_url": "https://layerzero.network",
        "how_it_works": "Bridge assets and interact with supported chains.",
        "requirements": "Web3 wallet required.",
        "reward_info": "Potential airdrop tokens.",
        "category_slug": "airdrop",
        "status": OpportunityStatus.NEEDS_VERIFICATION,
        "verification_status": VerificationStatus.UNVERIFIED,
        "is_free": True,
        "requires_deposit": False,
    },
    {
        "name": "Remote Data Entry Job",
        "slug": "remote-data-entry-job",
        "description": "Work from home as a data entry specialist.",
        "official_url": None,
        "how_it_works": "Apply, get accepted, complete data entry tasks weekly.",
        "requirements": "Computer, internet, basic English.",
        "reward_info": "₦150,000 - ₦350,000 monthly.",
        "category_slug": "jobs",
        "status": OpportunityStatus.ACTIVE,
        "verification_status": VerificationStatus.UNVERIFIED,
        "is_free": True,
        "requires_deposit": False,
    },
]


async def main() -> None:
    await init_db()
    async with async_session() as session:
        for data in DEMO_OPPORTUNITIES:
            existing = await session.execute(
                select(Opportunity).where(Opportunity.slug == data["slug"])
            )
            if existing.scalars().first():
                print(f"↷ Skipped (exists): {data['name']}")
                continue

            # Find matching category
            cat_result = await session.execute(
                select(Category).where(Category.slug == data["category_slug"])
            )
            category = cat_result.scalars().first()

            opp = Opportunity(
                name=data["name"],
                slug=data["slug"],
                description=data["description"],
                official_url=data["official_url"],
                how_it_works=data["how_it_works"],
                requirements=data["requirements"],
                reward_info=data["reward_info"],
                category_id=category.id if category else None,
                status=data["status"],
                verification_status=data["verification_status"],
                is_free=data["is_free"],
                requires_deposit=data["requires_deposit"],
            )
            session.add(opp)
            print(f"✓ Added: {data['name']}")
        await session.commit()
    print("Done.")


if __name__ == "__main__":
    asyncio.run(main())