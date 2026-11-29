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


class DiscussionModeration(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REMOVED = "removed"


class DiscussionModeration(str, Enum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REMOVED = "removed"


class ModerationSubjectType(str, Enum):
    COMMUNITY_REPORT = "community_report"
    PLATFORM_CORRECTION_REQUEST = "platform_correction_request"
    COMMUNITY_REPORT_FLAG = "community_report_flag"
    COMMUNITY_REPORT_VOTE_ACCOUNT = "community_report_vote_account"
    DISCUSSION_POST = "discussion_post"
    OPPORTUNITY_DISCOVERY_CANDIDATE = "opportunity_discovery_candidate"
    OPPORTUNITY_DISCOVERY_RUN = "opportunity_discovery_run"
    OPPORTUNITY_DISCOVERY_SOURCE = "opportunity_discovery_source"
    OPPORTUNITY_DISCOVERY_CONTROL = "opportunity_discovery_control"
    OPPORTUNITY_INTAKE_CANDIDATE = "opportunity_intake_candidate"
    OPPORTUNITY_INTAKE_SOURCE = "opportunity_intake_source"


class RiskSeverity(str, Enum):
    INFO = "info"          # Neutral fact, not a warning
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"