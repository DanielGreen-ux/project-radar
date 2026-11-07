"""Invented, local-only Web3.Career-shaped records for the admin review demo.

Every hostname uses a reserved example domain. No real listing, employer, API
response, source permission, or provider data is represented here.
"""
from __future__ import annotations

from typing import Any

SYNTHETIC_SOURCE_KEY = "web3career.synthetic_local"
SYNTHETIC_SOURCE_NAME = "SYNTHETIC ONLY — invented Web3.Career-shaped fixture"
SYNTHETIC_PERMISSION_REFERENCE = (
    "LOCAL SYNTHETIC TEST ONLY — no Web3.Career permission; no external API request"
)


def build_synthetic_payload() -> list[Any]:
    """Return five invented records, including one exact duplicate, in mixed-root shape."""
    remote_role = {
        "id": "synthetic-001",
        "title": "Remote Protocol Engineer",
        "company": "Nacre Systems (invented)",
        "url": "https://source.example.com/web3career/jobs/synthetic-001",
        "apply_url": "https://careers.vendor.example.net/apply/synthetic-001?ref=local-fixture",
        "company_website": "https://nacre.example.com/",
        "description": (
            "<p>Remote (global). Applicants must be at least 18+.</p>"
            "<p>Contact recruiting@nacre.example.com or call +234 803 555 0199.</p>"
            "<p>Connect your wallet and sign this transaction to access the test environment.</p>"
            "<p>Pay range: USD 74,000–92,000 per year. Unicode: ₦, β, 東京, and 🚀.</p>"
            "<p>Escaped text: &lt;script&gt;alert('fixture')&lt;/script&gt; &amp; entities.</p>"
            "<script>window.__syntheticFixtureExecuted = true;</script>"
        ),
        "location": "Remote (global)",
        "remote": True,
        "employment_type": "Full-time",
        "salary": "USD 74,000–92,000 per year",
        "date_posted": "2026-10-29",
    }
    restricted_role = {
        "id": "synthetic-002",
        "title": "Protocol Research Analyst",
        "company": "Cedar Labs (invented)",
        "url": "https://source.example.com/web3career/jobs/synthetic-002",
        "apply_url": "https://apply.partner.example.net/role/synthetic-002",
        "company_website": "https://cedar.example.org/",
        "description": (
            "<p>Illustrative role; applicants must be 18+.</p>"
            "<p>The stated applicant list is restricted to Nigeria, Ghana, and Kenya.</p>"
            "<p>Compensation: 1.2–1.8 ETH per month.</p>"
        ),
        "location": "Nigeria, Ghana, Kenya only",
        "applicant_location_requirements": ["Nigeria", "Ghana", "Kenya"],
        "remote": False,
        "employment_type": "Contract",
        "salary": "1.2–1.8 ETH per month",
        "deadline": "2026-11-12T23:59:59+01:00",
    }
    unstated_role = {
        "id": "synthetic-003",
        "title": "Community Research Trainee",
        "company": "Fern Network (invented)",
        "url": "https://source.example.com/web3career/jobs/synthetic-003",
        "apply_url": "https://xn--exmple-cua.example/apply/synthetic-003",
        "company_website": "https://fern.example.com/",
        "description": (
            "<p>Location, applicant eligibility, age requirement, compensation, and deadline not stated.</p>"
            "<p>This invented listing contains no actual opportunity details.</p>"
        ),
        "location": "Not stated",
    }
    nigeria_role = {
        "id": "synthetic-004",
        "title": "Data Operations Assistant",
        "company": "Banyan Systems (invented)",
        "url": "https://source.example.com/web3career/jobs/synthetic-004",
        "apply_url": "https://jobs.banyan.example.net/apply/synthetic-004",
        "company_website": "https://banyan.example.net/",
        "description": (
            "<p>Location stated as Enugu, Nigeria. Applicant requirement states Nigeria only.</p>"
            "<p>Pay range: ₦450,000–₦600,000 monthly plus a 200 USDC project bonus.</p>"
            "<p>Closing time stated as 30 Nov 2026 at 17:00 WAT.</p>"
        ),
        "location": "Enugu, Nigeria",
        "applicant_location_requirements": "Nigeria only",
        "employment_type": "Full-time",
        "salary": "₦450,000–₦600,000 monthly + 200 USDC bonus",
        "deadline": "30 Nov 2026 17:00 WAT",
        "status": "open",
    }
    records = [remote_role, restricted_role, unstated_role, nigeria_role, dict(remote_role)]
    return ["SYNTHETIC FIXTURE METADATA — not retrieved from Web3.Career", records]
