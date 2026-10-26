from enum import Enum


class OpportunityStatus(str, Enum):
    ACTIVE = "active"                       # 🟢
    NEEDS_VERIFICATION = "needs_verification"  # 🟡
    CLOSED = "closed"                       # 🔴
    HIGH_RISK = "high_risk"                 # ⚠️
    INFORMATION_ONLY = "information_only"   # 🔵


class VerificationStatus(str, Enum):
    UNVERIFIED = "unverified"               # No admin or official source check
    PARTIALLY_VERIFIED = "partially_verified"  # Some signals checked
    VERIFIED = "verified"                   # Admin-reviewed
    DISPUTED = "disputed"                   # Conflicting community reports


class RiskLevel(str, Enum):
    UNKNOWN = "unknown"
    LOW = "low"
    MODERATE = "moderate"
    HIGH = "high"
    CRITICAL = "critical"


class SourceType(str, Enum):
    OFFICIAL = "official"
    COMMUNITY = "community"
    AUTOMATED = "automated"
    ADMIN = "admin"


class ReportType(str, Enum):
    PAYMENT_RECEIVED = "payment_received"
    WITHDRAWAL_ISSUE = "withdrawal_issue"
    ACCOUNT_PROBLEM = "account_problem"
    REFERRAL_REWARD = "referral_reward"
    SUSPICIOUS_ACTIVITY = "suspicious_activity"
    PLATFORM_CLOSED = "platform_closed"
    OTHER = "other"


class ReportModeration(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    FLAGGED = "flagged"
    REMOVED = "removed"


class ModerationSubjectType(str, Enum):
    COMMUNITY_REPORT = "community_report"
    PLATFORM_CORRECTION_REQUEST = "platform_correction_request"
    COMMUNITY_REPORT_FLAG = "community_report_flag"
    COMMUNITY_REPORT_VOTE_ACCOUNT = "community_report_vote_account"


class RiskSeverity(str, Enum):
    INFO = "info"          # Neutral fact, not a warning
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"