"""
Temporary seeder for Phase 4B testing: adds risk indicators, sources,
and community reports to existing demo opportunities.
Run: python -m scripts.seed_demo_relations
"""
import asyncio
from sqlmodel import select

from app.database import async_session, init_db
from app.models import (
    Opportunity,
    RiskIndicator,
    Source,
    CommunityReport,
    RiskSeverity,
    SourceType,
    ReportType,
    ReportModeration,
)


# Signals keyed by opportunity slug
RISK_DATA = {
    "binance-referral-program": [
        {
            "code": "kyc_requirement",
            "label": "Requires KYC for full features",
            "detail": "Full rewards may require identity verification.",
            "severity": RiskSeverity.INFO,
            "source": SourceType.OFFICIAL,
        },
        {
            "code": "regional_withdrawal_reports",
            "label": "Reports of delayed withdrawals",
            "detail": "Some community members report withdrawal delays from certain regions.",
            "severity": RiskSeverity.MEDIUM,
            "source": SourceType.COMMUNITY,
        },
    ],
    "layerzero-airdrop": [
        {
            "code": "unverified_token",
            "label": "Airdrop not yet confirmed",
            "detail": "No official confirmation of token distribution has been published.",
            "severity": RiskSeverity.HIGH,
            "source": SourceType.AUTOMATED,
        },
        {
            "code": "wallet_interaction_required",
            "label": "Requires Web3 wallet interaction",
            "detail": "Interacting with smart contracts carries inherent risk.",
            "severity": RiskSeverity.INFO,
            "source": SourceType.OFFICIAL,
        },
    ],
    "remote-data-entry-job": [
        {
            "code": "no_official_source",
            "label": "No official source provided",
            "detail": "No official URL or company name is listed on this opportunity.",
            "severity": RiskSeverity.MEDIUM,
            "source": SourceType.ADMIN,
        },
    ],
}


SOURCES = {
    "binance-referral-program": [
        {
            "source_type": SourceType.OFFICIAL,
            "url": "https://www.binance.com/referral",
            "title": "Binance Referral Program — Official Page",
            "is_verified": True,
        },
        {
            "source_type": SourceType.COMMUNITY,
            "url": None,
            "title": "Community reports from Radar users",
            "notes": "Aggregated feedback from users who participated.",
            "is_verified": False,
        },
    ],
    "layerzero-airdrop": [
        {
            "source_type": SourceType.OFFICIAL,
            "url": "https://layerzero.network",
            "title": "LayerZero Official Website",
            "is_verified": True,
        },
        {
            "source_type": SourceType.AUTOMATED,
            "url": None,
            "title": "Radar Automated Analysis",
            "notes": "Signals detected by Radar's analyzer.",
            "is_verified": False,
        },
    ],
    "remote-data-entry-job": [
        {
            "source_type": SourceType.ADMIN,
            "url": None,
            "title": "Manual submission",
            "notes": "No official source provided. Pending verification.",
            "is_verified": False,
        },
    ],
}


REPORTS = {
    "binance-referral-program": [
        {
            "display_name": "Chinedu_001",
            "report_type": ReportType.PAYMENT_RECEIVED,
            "body": "I got my commission after 2 days. It's legit so far.",
            "moderation_state": ReportModeration.APPROVED,
        },
        {
            "display_name": "AdaezeCrypto",
            "report_type": ReportType.WITHDRAWAL_ISSUE,
            "body": "I'm still waiting for my withdrawal. It's been 5 days now.",
            "moderation_state": ReportModeration.APPROVED,
        },
    ],
    "layerzero-airdrop": [
        {
            "display_name": "Web3Fan",
            "report_type": ReportType.SUSPICIOUS_ACTIVITY,
            "body": "The site asked me to connect my wallet and sign several transactions. Be careful.",
            "moderation_state": ReportModeration.APPROVED,
        },
    ],
    "remote-data-entry-job": [],
}


async def main() -> None:
    await init_db()
    async with async_session() as session:
        for slug in ["binance-referral-program", "layerzero-airdrop", "remote-data-entry-job"]:
            result = await session.execute(
                select(Opportunity).where(Opportunity.slug == slug)
            )
            opp = result.scalars().first()
            if not opp:
                print(f"↷ Skipped (opportunity not found): {slug}")
                continue

            # Risk indicators
            for r in RISK_DATA.get(slug, []):
                existing = await session.execute(
                    select(RiskIndicator)
                    .where(RiskIndicator.opportunity_id == opp.id)
                    .where(RiskIndicator.code == r["code"])
                )
                if existing.scalars().first():
                    continue
                session.add(RiskIndicator(opportunity_id=opp.id, **r))
                print(f"✓ Risk: {slug} → {r['label']}")

            # Sources
            for s in SOURCES.get(slug, []):
                existing = await session.execute(
                    select(Source)
                    .where(Source.opportunity_id == opp.id)
                    .where(Source.title == s["title"])
                )
                if existing.scalars().first():
                    continue
                session.add(Source(opportunity_id=opp.id, **s))
                print(f"✓ Source: {slug} → {s['title']}")

            # Community reports
            for r in REPORTS.get(slug, []):
                existing = await session.execute(
                    select(CommunityReport)
                    .where(CommunityReport.opportunity_id == opp.id)
                    .where(CommunityReport.body == r["body"])
                )
                if existing.scalars().first():
                    continue
                session.add(CommunityReport(opportunity_id=opp.id, **r))
                print(f"✓ Report: {slug} → {r['display_name']}")

        await session.commit()
    print("Done.")


if __name__ == "__main__":
    asyncio.run(main())