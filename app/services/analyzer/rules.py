from app.services.analyzer.schemas import Signal
from app.models.enums import RiskLevel


MAX_AGGREGATE_WEIGHT = 15


def score(signals: list[Signal]) -> tuple[int, RiskLevel]:
    """
    Aggregate signal weights into a 0-10 risk score and RiskLevel.
    Informational signals (weight 0) don't count toward the score.
    """
    # Sum only signals with weight > 0
    weighted_total = sum(s.weight for s in signals if s.weight > 0)
    total = min(weighted_total, MAX_AGGREGATE_WEIGHT)

    # If the site is unreachable or blocked, mark as UNKNOWN rather than LOW.
    if any(s.code in ("site_unreachable", "blocked_url") for s in signals):
        return 0, RiskLevel.UNKNOWN

    if total == 0:
        return 0, RiskLevel.LOW if signals == [] else RiskLevel.UNKNOWN
    if total <= 3:
        return total, RiskLevel.LOW
    if total <= 7:
        return total, RiskLevel.MODERATE
    if total <= 11:
        return total, RiskLevel.HIGH
    return 10, RiskLevel.CRITICAL


def build_assessment(
    risk_level: RiskLevel,
    signal_count: int,
    signals: list[Signal] | None = None,
) -> str:
    """
    Never says "this is a scam". Always communicates uncertainty.
    Uses the actual count of risk indicators (weight > 0).
    """
    signals = signals or []

    # Blocked URL
    if any(s.code == "blocked_url" for s in signals):
        return "This address can't be analyzed by Radar."

    # Site unreachable
    if any(s.code == "site_unreachable" for s in signals):
        return (
            "Radar could not reach this site from our servers. This could be temporary, "
            "a regional block, or a sign the platform is offline. Try again later or check "
            "the site manually."
        )

    # Count only weighted indicators (exclude informational)
    weighted_count = sum(1 for s in signals if s.weight > 0)
    plural = "" if weighted_count == 1 else "s"

    if weighted_count == 0:
        return "No risk indicators were detected in the checks Radar ran."

    if risk_level == RiskLevel.LOW:
        return (
            f"{weighted_count} risk indicator{plural} detected. "
            "Review the evidence below before participating."
        )
    if risk_level == RiskLevel.MODERATE:
        return (
            f"{weighted_count} risk indicators detected. Proceed with caution and verify "
            "independently before sharing information or funds."
        )
    if risk_level == RiskLevel.HIGH:
        return (
            f"{weighted_count} notable risk indicators detected. We recommend against "
            "depositing money or sharing personal data until you've independently "
            "verified the platform."
        )
    if risk_level == RiskLevel.CRITICAL:
        return (
            f"{weighted_count} strong risk indicators detected. Many of the signals Radar "
            "looks for were found together. Do not send money or personal details until "
            "you have verified this independently."
        )
    return "Analysis incomplete. Please try again."

DISCLAIMERS = [
    "Automated analysis cannot guarantee whether a platform is legitimate.",
    "Results are based on publicly available information at the time of checking.",
    "Be careful before paying money or sharing personal details, and verify an opportunity independently first.",
]