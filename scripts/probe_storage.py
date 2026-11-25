#!/usr/bin/env python3
"""Probe the Railway Bucket directly, inside the app's own environment.

    cd ~/radar
    .venv312/bin/python ~/tools/probe

Reads the same variables the app reads, and reports which name each setting
came from. Writes one test object, reads it back, deletes it again.

Prints no secrets: the bucket name is shown truncated, keys only as lengths.
"""
from __future__ import annotations

import asyncio
import sys
import uuid

sys.path.insert(0, "/app" if False else ".")

NAMES = {
    "endpoint": ("ENDPOINT", "S3_ENDPOINT", "AWS_ENDPOINT_URL", "AWS_S3_ENDPOINT"),
    "region": ("REGION", "S3_REGION", "AWS_REGION", "AWS_DEFAULT_REGION"),
    "bucket": ("BUCKET", "S3_BUCKET", "AWS_S3_BUCKET", "AWS_S3_BUCKET_NAME",
               "AWS_STORAGE_BUCKET_NAME", "BUCKET_NAME"),
    "access_key_id": ("ACCESS_KEY_ID", "S3_ACCESS_KEY_ID", "AWS_ACCESS_KEY_ID"),
    "secret_access_key": ("SECRET_ACCESS_KEY", "S3_SECRET_ACCESS_KEY", "AWS_SECRET_ACCESS_KEY"),
}


def resolve(key: str) -> tuple[str, str]:
    import os
    for name in NAMES[key]:
        value = (os.getenv(name) or "").strip()
        if value:
            return value, name
    return "", "(not set)"


async def main() -> int:
    import os

    backend = (os.getenv("IMAGE_STORAGE_BACKEND") or "").strip().lower() or "(not set)"
    print(f"IMAGE_STORAGE_BACKEND   {backend}")
    print(f"ADDRESSING_STYLE        {(os.getenv('ADDRESSING_STYLE') or '').strip() or '(default: virtual)'}")
    print("")
    resolved = {}
    for key in NAMES:
        value, name = resolve(key)
        resolved[key] = value
        if key == "bucket":
            shown = f"{value[:18]}... ({len(value)} chars)" if value else "(empty)"
        elif key in ("access_key_id", "secret_access_key"):
            shown = f"SET ({len(value)} chars)" if value else "(empty)"
        else:
            shown = value or "(empty)"
        print(f"{key:18} from {name:24} {shown}")

    missing = [k for k, v in resolved.items() if not v]
    print("")
    if missing:
        print("MISSING:", ", ".join(missing))
        print("Nothing was attempted.")
        return 2
    if backend != "s3":
        print(f"IMAGE_STORAGE_BACKEND is {backend!r}, not 's3'. The app will not")
        print("use the bucket at all. Set it to s3.")
        return 2

    try:
        import boto3
        from botocore.config import Config
    except ImportError:
        print("boto3 is not installed in this interpreter.")
        return 2
    print(f"boto3                   {boto3.__version__}")

    region = resolved["region"]
    signing_region = "us-east-1" if region.lower() in ("", "auto") else region
    style = (os.getenv("ADDRESSING_STYLE") or "virtual").strip().lower()

    print("")
    print(f"attempting with endpoint={resolved['endpoint']} style={style} "
          f"signing-region={signing_region}")
    client = boto3.client(
        "s3",
        endpoint_url=resolved["endpoint"],
        region_name=signing_region,
        aws_access_key_id=resolved["access_key_id"],
        aws_secret_access_key=resolved["secret_access_key"],
        config=Config(signature_version="s3v4", s3={"addressing_style": style},
                      retries={"max_attempts": 1}, connect_timeout=10, read_timeout=20),
    )

    key = f"submissions/{uuid.uuid4().hex}.webp"
    payload = b"probe-payload" * 8
    try:
        client.put_object(Bucket=resolved["bucket"], Key=key, Body=payload,
                          ContentType="image/webp")
        print("put_object              OK")
    except Exception as exc:
        print(f"put_object              FAILED: {type(exc).__name__}")
        print(f"  detail: {str(exc)[:300]}")
        code = getattr(getattr(exc, "response", {}), "get", lambda *_: None)("Error", {})
        if isinstance(code, dict) and code.get("Code"):
            print(f"  s3 error code: {code.get('Code')}")
        try:
            from botocore.exceptions import EndpointConnectionError
            if isinstance(exc, EndpointConnectionError):
                print("  -> the endpoint host did not answer. Usually ENDPOINT is")
                print("     wrong, or ADDRESSING_STYLE does not match the bucket.")
        except ImportError:
            pass
        return 1

    try:
        got = client.get_object(Bucket=resolved["bucket"], Key=key)["Body"].read()
        print(f"get_object              {'OK, bytes match' if got == payload else 'OK but bytes differ'}")
    except Exception as exc:
        print(f"get_object              FAILED: {type(exc).__name__}: {str(exc)[:200]}")
    finally:
        try:
            client.delete_object(Bucket=resolved["bucket"], Key=key)
            print("delete_object           OK (test object removed)")
        except Exception as exc:
            print(f"delete_object           FAILED: {type(exc).__name__}")
            print(f"  a stray object remains at {key}")

    print("")
    print("If all three passed, the credentials and URL style are correct and the")
    print("problem is above this layer.")
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
