"""Helpers for authenticated manual API smoke tests.

Set RADAR_TEST_EMAIL and RADAR_TEST_PASSWORD to an existing local QA account.
Successful report/suggestion calls write permanent rows; set
RADAR_ALLOW_TEST_WRITES=YES only when the app points at an isolated QA database.
"""
import os
import re


async def login_and_csrf(client):
    email = os.getenv("RADAR_TEST_EMAIL", "").strip()
    password = os.getenv("RADAR_TEST_PASSWORD", "")
    if not email or not password:
        return None

    page = await client.get("/account/login")
    match = re.search(r'name="csrf_token" value="([^"]+)"', page.text)
    if page.status_code != 200 or not match:
        raise RuntimeError("Could not load the account login form/CSRF token.")
    response = await client.post(
        "/account/login",
        data={
            "csrf_token": match.group(1),
            "email": email,
            "password": password,
            "next": "/",
        },
        follow_redirects=False,
    )
    if response.status_code != 303:
        raise RuntimeError(f"QA account sign-in failed: HTTP {response.status_code}")

    homepage = await client.get("/")
    match = re.search(r'<meta name="csrf-token" content="([^"]+)"', homepage.text)
    if homepage.status_code != 200 or not match:
        raise RuntimeError("Could not load the public API CSRF token.")
    return {"X-CSRF-Token": match.group(1)}


def test_writes_allowed() -> bool:
    return os.getenv("RADAR_ALLOW_TEST_WRITES", "").upper() == "YES"
