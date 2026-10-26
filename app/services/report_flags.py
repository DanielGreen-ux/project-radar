"""Categories and guardrails for signed-in public-report review flags."""

REPORT_FLAG_REASON_LABELS = {
    "inaccurate": "Possible factual inaccuracy",
    "personal_information": "Personal information",
    "abuse": "Abusive or harmful content",
    "spam": "Spam or irrelevant content",
    "other": "Other concern",
}

REPORT_FLAG_MAX_DETAILS_LENGTH = 1000
REPORT_FLAG_WINDOW_SECONDS = 60 * 60
REPORT_FLAG_MAX_PER_ACCOUNT_PER_WINDOW = 10
REPORT_FLAG_MAX_PER_IP_PER_WINDOW = 20
