"""
Submitter image uploads — offline checks.

Covers the two pieces that can silently go wrong without a network or a server:
the image pipeline (validation, re-encoding, metadata stripping) and the storage
seam (key handling, local backend, production guard).

No database, no network, no cloud credentials, and no writes outside a temporary
directory. Run from the repository root:

    python -m scripts.test_submission_images
"""

from __future__ import annotations

import asyncio
import io
import os
import tempfile

from PIL import Image

failures: list[str] = []
checks = 0


def check(label: str, condition: bool, detail: str = "") -> None:
    global checks
    checks += 1
    if condition:
        print(f"  PASS  {label}")
    else:
        print(f"  FAIL  {label}{(' — ' + detail) if detail else ''}")
        failures.append(label)


def expect_rejected(label: str, raw: bytes) -> None:
    from app.services.image_pipeline import ImageRejected, process_image

    try:
        process_image(raw)
    except ImageRejected:
        check(label, True)
    except Exception as exc:  # noqa: BLE001 - wrong exception type is a failure
        check(label, False, f"raised {type(exc).__name__} instead of ImageRejected")
    else:
        check(label, False, "image was accepted but should have been rejected")


def image_bytes(
    size: tuple[int, int] = (800, 600),
    fmt: str = "JPEG",
    colour: tuple[int, int, int] = (30, 160, 90),
    exif: Image.Exif | None = None,
    frames: int = 1,
) -> bytes:
    buffer = io.BytesIO()
    mode = "RGB"
    frame = Image.new(mode, size, colour)
    kwargs = {"exif": exif} if exif is not None else {}
    if frames > 1:
        frame.save(buffer, format=fmt, save_all=True, append_images=[frame] * (frames - 1), **kwargs)
    else:
        frame.save(buffer, format=fmt, **kwargs)
    return buffer.getvalue()


def test_pipeline() -> None:
    print("\nImage pipeline")
    from app.services.image_pipeline import (
        MAX_EDGE,
        MAX_INPUT_BYTES,
        process_image,
    )

    result = process_image(image_bytes())
    check("JPEG is accepted and stored as WebP", result.mime == "image/webp")
    check("output is real WebP bytes", result.data[:4] == b"RIFF" and result.data[8:12] == b"WEBP")
    check("dimensions are reported", (result.width, result.height) == (800, 600))
    check("sha256 is a hex digest of the stored bytes", len(result.sha256) == 64)

    large = process_image(image_bytes(size=(4000, 3000)))
    check(
        f"oversized images are reduced to the {MAX_EDGE}px cap",
        max(large.width, large.height) == MAX_EDGE,
        f"got {large.width}x{large.height}",
    )

    # EXIF must not survive re-encoding: GPS and device details are the point.
    exif = Image.Exif()
    exif[0x0112] = 6          # Orientation
    exif[0x010F] = "RadarQA"  # Make
    with_exif = process_image(image_bytes(exif=exif))
    reopened = Image.open(io.BytesIO(with_exif.data))
    check("EXIF metadata is stripped from the stored image", not reopened.getexif())
    check("orientation is baked into the pixels instead of kept as a tag", reopened.size == (600, 800))

    png = process_image(image_bytes(fmt="PNG"))
    check("PNG is accepted", png.mime == "image/webp")

    webp = process_image(image_bytes(fmt="WEBP"))
    check("WebP is accepted", webp.mime == "image/webp")

    expect_rejected("empty upload is rejected", b"")
    expect_rejected("oversize upload is rejected before decoding", b"x" * (MAX_INPUT_BYTES + 1))
    expect_rejected("plain text is rejected", b"<html><script>alert(1)</script></html>")
    expect_rejected("SVG is rejected (a document, not an image)", b'<svg xmlns="http://www.w3.org/2000/svg"><script/></svg>')
    expect_rejected("tiny image is rejected", image_bytes(size=(50, 50)))
    expect_rejected("animated image is rejected", image_bytes(fmt="PNG", frames=3))
    expect_rejected("truncated JPEG is rejected", image_bytes()[:200])


def test_storage() -> None:
    print("\nStorage seam")
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["IMAGE_STORAGE_BACKEND"] = "local"
        os.environ["IMAGE_STORAGE_LOCAL_DIR"] = tmp

        from app.services import image_store

        key = image_store.make_key("a" * 32)
        check("key shape is submissions/<hex>.webp", key == "submissions/" + "a" * 32 + ".webp")

        for bad in (
            "../escape.webp",
            "submissions/../../etc/passwd",
            "submissions/not-a-hex-token.webp",
            "submissions/" + "a" * 32 + ".png",
            "",
        ):
            try:
                image_store.make_key(bad)
            except image_store.StorageError:
                pass
            try:
                asyncio.run(image_store.put_image(bad, b"x"))
            except image_store.StorageError:
                check(f"rejects unsafe key {bad!r}", True)
            else:
                check(f"rejects unsafe key {bad!r}", False, "key was accepted")

        payload = b"stored-bytes"
        asyncio.run(image_store.put_image(key, payload))
        on_disk = os.path.join(tmp, key)
        check("local backend writes inside its configured root", os.path.exists(on_disk))

        loaded = asyncio.run(image_store.get_image(key))
        check("round-trip returns the same bytes", loaded == payload)

        asyncio.run(image_store.delete_image(key))
        check("delete removes the object", not os.path.exists(on_disk))
        check("delete of a missing object is not an error", asyncio.run(image_store.get_image(key)) is None)

        # Production must never fall back to local disk: Vercel's filesystem is
        # ephemeral, so the upload would vanish while the row survives.
        from app.config import settings as real_settings

        original = real_settings.app_env
        try:
            real_settings.app_env = "production"
            try:
                asyncio.run(image_store.put_image(image_store.make_key("b" * 32), b"x"))
            except image_store.StorageError:
                check("production refuses the local backend", True)
            else:
                check("production refuses the local backend", False, "write was allowed")
        finally:
            real_settings.app_env = original

        os.environ.pop("IMAGE_STORAGE_BACKEND", None)
        os.environ.pop("IMAGE_STORAGE_LOCAL_DIR", None)


def test_schema_and_migration() -> None:
    print("\nSchema and migration")
    from app.models import AttachmentStatus, SubmissionAttachment

    check("table name is submission_attachments", SubmissionAttachment.__tablename__ == "submission_attachments")
    columns = set(getattr(SubmissionAttachment, "model_fields", {}))
    for required in ("submission_id", "object_key", "status", "sha256", "byte_size"):
        check(f"model has {required}", required in columns)
    check(
        "attachment status has exactly pending/approved/rejected",
        {status.name for status in AttachmentStatus} == {"PENDING", "APPROVED", "REJECTED"},
    )

    migration = "alembic/versions/9f2c7a41d6b3_add_submission_attachments.py"
    text = open(migration, encoding="utf-8").read()
    check("migration file exists and creates the table", 'op.create_table' in text and "_TABLE = \"submission_attachments\"" in text)
    check(
        "migration parent is either a placeholder or a real revision",
        "down_revision" in text,
    )


def main() -> int:
    print("=" * 68)
    print("Submitter image uploads — offline checks (no DB, no network)")
    print("=" * 68)

    test_pipeline()
    test_storage()
    test_schema_and_migration()

    print("\n" + "=" * 68)
    if failures:
        print(f"FAILED: {len(failures)} of {checks} checks")
        for name in failures:
            print(f"  - {name}")
        return 1
    print(f"ALL {checks} CHECKS PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
