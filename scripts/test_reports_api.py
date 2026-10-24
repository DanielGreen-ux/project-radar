"""Manual authenticated API tester for community reports.

Run against an app backed by an isolated QA database. By default this script
only verifies that signed-out requests are rejected (no database writes).
For authenticated tests, set RADAR_TEST_EMAIL and RADAR_TEST_PASSWORD. To run
cases that create permanent report rows, also set RADAR_ALLOW_TEST_WRITES=YES.
"""
import asyncio

import httpx

try:
    from scripts.api_test_support import login_and_csrf, test_writes_allowed
except ModuleNotFoundError:
    from api_test_support import login_and_csrf, test_writes_allowed


BASE = "http://127.0.0.1:8000"


async def main() -> None:
    async with httpx.AsyncClient(base_url=BASE, timeout=30.0) as client:
        headers = await login_and_csrf(client)
        payload = {
            "opportunity_id": 1,
            "report_type": "payment_received",
            "body": "Received my commission within two days, no issues at all.",
        }

        if headers is None:
            response = await client.post("/api/reports", json=payload)
            print(f"Signed-out contribution gate: HTTP {response.status_code}")
            if response.status_code != 401:
                raise SystemExit("Expected HTTP 401; no account-gate test passed.")
            print("PASS — signed-out requests cannot create a report.")
            print("For authorized checks, set RADAR_TEST_EMAIL and RADAR_TEST_PASSWORD.")
            return

        if not test_writes_allowed():
            response = await client.post(
                "/api/reports",
                json={**payload, "report_type": "not-a-real-type"},
                headers=headers,
            )
            print(f"Authenticated non-writing validation check: HTTP {response.status_code}")
            if response.status_code != 400:
                raise SystemExit("Expected HTTP 400 for an invalid report type.")
            print("PASS — authenticated API and CSRF validation are active; no row was written.")
            print("Set RADAR_ALLOW_TEST_WRITES=YES only for an isolated QA database to run write cases.")
            return

        async def post(label: str, data: dict) -> httpx.Response:
            print(f"\n=== {label} ===")
            response = await client.post("/api/reports", json=data, headers=headers)
            print(f"Status: {response.status_code}\nBody:   {response.text}")
            return response

        await post("Valid report (writes one row)", payload)
        await post("Rate limit", {
            "opportunity_id": 1,
            "report_type": "payment_received",
            "body": "A second report to confirm the short rate limit.",
        })
        await post("Honeypot", {
            "opportunity_id": 1,
            "report_type": "payment_received",
            "body": "Bot report attempt for the honeypot test.",
            "website": "http://spam.example",
        })
        await post("Invalid report type", {
            "opportunity_id": 1,
            "report_type": "hacked_type",
            "body": "Testing invalid report type value.",
        })
        await post("Short body", {
            "opportunity_id": 1,
            "report_type": "payment_received",
            "body": "short",
        })
        await post("Script-tag sanitization", {
            "opportunity_id": 1,
            "report_type": "suspicious_activity",
            "body": "<script>alert('xss')</script>Real report text here about the platform.",
        })


if __name__ == "__main__":
    asyncio.run(main())