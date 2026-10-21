"""
Standalone analyzer test.
Usage: python -m scripts.test_analyzer <url>
"""
import asyncio
import sys
import json

from app.services.analyzer.orchestrator import analyze_url


async def main(url: str) -> None:
    print(f"\n🔍 Analyzing: {url}\n")
    result = await analyze_url(url)

    print(f"⏱  {result.duration_ms} ms")
    print(f"🎯 Risk score: {result.risk_score}/10  ({result.risk_level.value})\n")

    if result.network.final_url:
        print(f"🌐 Final URL: {result.network.final_url}")
    if result.network.status_code:
        print(f"📡 HTTP status: {result.network.status_code}")
    if result.domain and result.domain.age_days is not None:
        print(f"📅 Domain age: {result.domain.age_days} days")

    print(f"\n⚠️  Signals detected: {len(result.signals)}")
    for s in result.signals:
        print(f"   [{s.severity.value}] {s.label}")
        if s.detail:
            print(f"        → {s.detail}")

    print(f"\n🧭 Assessment:\n   {result.assessment}\n")
    print("ℹ️  Disclaimers:")
    for d in result.disclaimers:
        print(f"   - {d}")

    print("\n--- Raw JSON ---")
    print(json.dumps(result.model_dump(mode="json"), indent=2, default=str))


if __name__ == "__main__":
    if len(sys.argv) < 2:
        print("Usage: python -m scripts.test_analyzer <url>")
        sys.exit(1)
    asyncio.run(main(sys.argv[1]))