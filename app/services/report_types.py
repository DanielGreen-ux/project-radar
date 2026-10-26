"""Shared display labels and filter options for community-report categories.

The stored ReportType enum values remain stable; these labels are presentation
copy shared by the public archive, opportunity pages, submission form, and
admin queue.
"""
from app.models import ReportType


REPORT_TYPE_LABELS = {
    ReportType.PAYMENT_RECEIVED.value: "Payment received",
    ReportType.WITHDRAWAL_ISSUE.value: "Withdrawal issue",
    ReportType.ACCOUNT_PROBLEM.value: "Account problem",
    ReportType.REFERRAL_REWARD.value: "Referral reward received",
    ReportType.SUSPICIOUS_ACTIVITY.value: "Suspicious activity",
    ReportType.PLATFORM_CLOSED.value: "Platform closed",
    ReportType.OTHER.value: "Other",
}

REPORT_TYPE_FILTERS = [
    ("all", "All categories"),
    *((report_type.value, REPORT_TYPE_LABELS[report_type.value]) for report_type in ReportType),
]
REPORT_TYPE_OPTIONS = REPORT_TYPE_FILTERS[1:]
VALID_REPORT_TYPE_KEYS = {report_type.value for report_type in ReportType}


def normalized_report_type(value: str | None) -> str:
    """Return a known ReportType value or `all` for missing/invalid filters."""
    candidate = (value or "").strip().lower()
    return candidate if candidate in VALID_REPORT_TYPE_KEYS else "all"
