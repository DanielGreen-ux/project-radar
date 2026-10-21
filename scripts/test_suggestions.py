"""
Test the tool suggestion endpoint.

Run: python -m scripts.test_suggestions
"""
import asyncio
import httpx


async def main():
    base = "http://127.0.0.1:8000/api/tool-suggestions"

    async with httpx.AsyncClient() as client:
        print("=" * 60)
        print("TOOL SUGGESTION ENDPOINT TEST")
        print("=" * 60)

        # Test 1 — valid submission
        print("\n[TEST 1] Valid submission")
        r = await client.post(base, json={
            "tool_name": "JWT Decoder",
            "category": "developer",
            "description": "A tool that decodes and inspects JWT tokens without sending them to a server.",
        })
        print(f"  Status: {r.status_code}")
        print(f"  Body:   {r.json()}")
        ok1 = r.status_code == 200 and "suggestion_id" in r.json()
        print(f"  {'✅' if ok1 else '❌'}")

        # Test 2 — rate limit (3 submissions allowed, 4th blocked)
        print("\n[TEST 2] Rate limit (submit 3 more)")
        for i in range(3):
            r = await client.post(base, json={
                "category": "other",
                "description": f"Test suggestion {i+2} for rate limit.",
            })
            print(f"  Attempt {i+2}: {r.status_code}")
        ok2 = r.status_code == 429
        print(f"  {'✅ Rate limited' if ok2 else '❌ Not rate limited'}")

        # Test 3 — honeypot (silent accept)
        print("\n[TEST 3] Honeypot")
        r = await client.post(base, json={
            "description": "Bot submission attempt for honeypot test.",
            "website": "http://spam.example",
        })
        print(f"  Status: {r.status_code}")
        print(f"  Body:   {r.json()}")
        ok3 = r.status_code == 200 and "suggestion_id" not in r.json()
        print(f"  {'✅ Silently accepted' if ok3 else '❌'}")

        # Test 4 — short description (422 from Pydantic)
        print("\n[TEST 4] Short description")
        r = await client.post(base, json={
            "category": "other",
            "description": "short",
        })
        print(f"  Status: {r.status_code}")
        ok4 = r.status_code == 422
        print(f"  {'✅' if ok4 else '❌'}")

        # Test 5 — invalid category (400 from our validator)
        print("\n[TEST 5] Invalid category")
        r = await client.post(base, json={
            "category": "hacked",
            "description": "Testing an invalid category value.",
        })
        print(f"  Status: {r.status_code}")
        print(f"  Body:   {r.json()}")
        ok5 = r.status_code == 400
        print(f"  {'✅' if ok5 else '❌'}")

        print("\n" + "=" * 60)
        print(f"SUMMARY: {sum([ok1, ok2, ok3, ok4, ok5])}/5 passed")
        print("=" * 60)


if __name__ == "__main__":
    asyncio.run(main())