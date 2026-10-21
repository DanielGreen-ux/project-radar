"""
Manual API tester for the community reports endpoint.
Uses httpx (already installed) — no curl needed.

Run: python -m scripts.test_reports_api
"""
import asyncio
import httpx


BASE = "http://127.0.0.1:8000/api/reports"


async def post(client: httpx.AsyncClient, label: str, payload: dict) -> None:
    print(f"\n=== {label} ===")
    try:
        r = await client.post(BASE, json=payload)
        print(f"Status: {r.status_code}")
        try:
            print(f"Body:   {r.json()}")
        except Exception:
            print(f"Body:   {r.text}")
    except httpx.HTTPError as e:
        print(f"HTTP error: {type(e).__name__}: {e}")


async def main() -> None:
    async with httpx.AsyncClient(timeout=30.0) as client:
        # Test 1 — valid submission
        await post(client, "Test 1 — Valid submission", {
            "opportunity_id": 1,
            "report_type": "payment_received",
            "body": "Received my commission within two days, no issues at all.",
            "display_name": "TestUser",
        })

        # Test 2 — rate limit (same IP, immediate)
        await post(client, "Test 2 — Rate limit", {
            "opportunity_id": 1,
            "report_type": "payment_received",
            "body": "Second submission quickly, should hit rate limit.",
        })

        # Test 3 — honeypot
        await post(client, "Test 3 — Honeypot", {
            "opportunity_id": 1,
            "report_type": "payment_received",
            "body": "This is a bot submission attempt.",
            "website": "http://spam.example",
        })

        # Test 4 — invalid report type
        await post(client, "Test 4 — Invalid report type", {
            "opportunity_id": 1,
            "report_type": "hacked_type",
            "body": "Testing invalid report type value.",
        })

        # Test 5 — short body (should 422)
        await post(client, "Test 5 — Short body", {
            "opportunity_id": 1,
            "report_type": "payment_received",
            "body": "short",
        })

        # Test 6 — script tag sanitization (should succeed but strip tags)
        await post(client, "Test 6 — Script tag sanitization", {
            "opportunity_id": 1,
            "report_type": "suspicious_activity",
            "body": "<script>alert('xss')</script>Real report text here about the platform.",
        })


if __name__ == "__main__":
    asyncio.run(main())