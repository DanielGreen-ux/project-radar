"""Manual authenticated tester for the tool-suggestion endpoint.

Signed-out mode only verifies the account gate. Successful requests create
permanent rows, so set RADAR_ALLOW_TEST_WRITES=YES only when the app uses an
isolated QA database.
"""
import asyncio
import httpx

try:
    from scripts.api_test_support import login_and_csrf, test_writes_allowed
except ModuleNotFoundError:
    from api_test_support import login_and_csrf, test_writes_allowed


BASE = "http://127.0.0.1:8000"


async def main():
    async with httpx.AsyncClient(base_url=BASE, timeout=30.0) as client:
        headers = await login_and_csrf(client)
        endpoint = "/api/tool-suggestions"
        valid = {
            "tool_name": "JWT Decoder",
            "category": "developer",
            "description": "A tool that decodes and inspects JWT tokens without sending them to a server.",
        }

        if headers is None:
            response = await client.post(endpoint, json=valid)
            print(f"Signed-out contribution gate: HTTP {response.status_code}")
            if response.status_code != 401:
                raise SystemExit("Expected HTTP 401; no account-gate test passed.")
            print("PASS — signed-out requests cannot create a tool suggestion.")
            print("For authorized checks, set RADAR_TEST_EMAIL and RADAR_TEST_PASSWORD.")
            return

        if not test_writes_allowed():
            response = await client.post(
                endpoint,
                json={**valid, "category": "not-a-category"},
                headers=headers,
            )
            print(f"Authenticated non-writing validation check: HTTP {response.status_code}")
            if response.status_code != 400:
                raise SystemExit("Expected HTTP 400 for an invalid category.")
            print("PASS — authenticated API and CSRF validation are active; no row was written.")
            print("Set RADAR_ALLOW_TEST_WRITES=YES only for an isolated QA database to run write cases.")
            return

        print("\n[TEST 1] Valid suggestion (writes a row)")
        response = await client.post(endpoint, json=valid, headers=headers)
        print(f"  Status: {response.status_code}\n  Body: {response.text}")
        if response.status_code != 200:
            raise SystemExit("Valid suggestion failed.")

        print("\n[TEST 2] Rate limit")
        for i in range(3):
            response = await client.post(endpoint, json={
                "category": "other",
                "description": f"Test suggestion {i+2} for rate limit.",
            }, headers=headers)
            print(f"  Attempt {i+2}: {response.status_code}")
        print("The account/IP limit should reject the fourth recent suggestion.")

        print("\n[TEST 3] Honeypot")
        response = await client.post(endpoint, json={
            "description": "Bot submission attempt for honeypot test.",
            "website": "http://spam.example",
        }, headers=headers)
        print(f"  Status: {response.status_code}\n  Body: {response.text}")

        print("\n[TEST 4] Short description")
        response = await client.post(endpoint, json={
            "category": "other", "description": "short",
        }, headers=headers)
        print(f"  Status: {response.status_code}")

        print("\n[TEST 5] Invalid category")
        response = await client.post(endpoint, json={
            "category": "hacked", "description": "Testing an invalid category value.",
        }, headers=headers)
        print(f"  Status: {response.status_code}\n  Body: {response.text}")


if __name__ == "__main__":
    asyncio.run(main())