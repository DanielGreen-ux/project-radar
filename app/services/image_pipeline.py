"""Validation and re-encoding for submitter-uploaded images.

Everything a stranger uploads is treated as hostile. The bytes are decoded and
re-encoded from scratch rather than stored as received, which:

  * strips EXIF/GPS metadata (phone screenshots carry device and location data),
  * normalises the format so a "png" that is really HTML or script cannot be
    served back from Radar's own domain,
  * bounds the size, so one upload cannot burn the storage allowance.

The module has no database, network, or framework dependency, so it can be
tested on its own.
"""

from __future__ import annotations

import hashlib
import io
from dataclasses import dataclass

from PIL import Image, ImageOps, UnidentifiedImageError

# Vercel caps a function request body at 4.5 MB, and the body also carries the
# form fields, so leave headroom under that ceiling.
MAX_INPUT_BYTES = 4 * 1024 * 1024
# Anything smaller than this is a thumbnail or an icon, not a useful preview.
MIN_EDGE = 200
# Stored previews are capped at this edge; large phone photos gain nothing here.
MAX_EDGE = 1600
# Decompression-bomb guard: refuse absurd pixel counts before decoding them.
MAX_PIXELS = 40_000_000
MAX_OUTPUT_BYTES = 400 * 1024
OUTPUT_QUALITY_STEPS = (82, 74, 66, 58)
# Raster formats only. SVG is deliberately absent: it is a document that can
# carry script, not an image, and must never be re-published from our domain.
ACCEPTED_FORMATS = ("JPEG", "PNG", "WEBP")
OUTPUT_MIME = "image/webp"


class ImageRejected(Exception):
    """A user-facing reason the upload was not accepted."""


@dataclass(frozen=True)
class ProcessedImage:
    """The stored bytes plus the facts worth keeping in the database."""

    data: bytes
    mime: str
    width: int
    height: int
    sha256: str
    source_bytes: int


def process_image(raw: bytes) -> ProcessedImage:
    """Decode, validate, re-encode.

    Raises ``ImageRejected`` with a reason that is safe to show the submitter.
    """
    if not raw:
        raise ImageRejected("Choose an image to upload.")
    if len(raw) > MAX_INPUT_BYTES:
        raise ImageRejected(
            f"That image is too large. Keep it under {MAX_INPUT_BYTES // (1024 * 1024)} MB."
        )

    # Set on the class, not the instance: Pillow reads it as a module setting.
    Image.MAX_IMAGE_PIXELS = MAX_PIXELS

    try:
        with Image.open(io.BytesIO(raw)) as probe:
            source_format = (probe.format or "").upper()
            probe.verify()
    except Image.DecompressionBombError:
        raise ImageRejected("That image is too large to process.") from None
    except (UnidentifiedImageError, OSError, ValueError):
        raise ImageRejected(
            "That file is not an image we can read. Send a JPEG, PNG or WebP."
        ) from None

    if source_format not in ACCEPTED_FORMATS:
        raise ImageRejected("Send a JPEG, PNG or WebP image.")

    try:
        with Image.open(io.BytesIO(raw)) as opened:
            # Honour the camera's rotation flag, then drop all metadata by
            # rebuilding the image: nothing from the original container survives.
            upright = ImageOps.exif_transpose(opened)
            if getattr(opened, "n_frames", 1) > 1:
                raise ImageRejected("Animated images are not supported.")
            if min(upright.size) < MIN_EDGE:
                raise ImageRejected(
                    f"That image is too small to be useful. Use at least {MIN_EDGE}×{MIN_EDGE} pixels."
                )
            canvas = upright.convert("RGB")
    except ImageRejected:
        raise
    except (UnidentifiedImageError, OSError, ValueError):
        raise ImageRejected(
            "That image could not be processed. Try re-saving it and sending it again."
        ) from None

    canvas.thumbnail((MAX_EDGE, MAX_EDGE), Image.LANCZOS)
    data = _encode(canvas)

    return ProcessedImage(
        data=data,
        mime=OUTPUT_MIME,
        width=canvas.width,
        height=canvas.height,
        sha256=hashlib.sha256(data).hexdigest(),
        source_bytes=len(raw),
    )


def _encode(canvas: Image.Image) -> bytes:
    """Encode to WebP, stepping quality down until the result fits."""
    for quality in OUTPUT_QUALITY_STEPS:
        buffer = io.BytesIO()
        canvas.save(buffer, format="WEBP", quality=quality, method=4)
        data = buffer.getvalue()
        if len(data) <= MAX_OUTPUT_BYTES:
            return data
    # The smallest quality step still did not fit: reject rather than store a
    # 2 MB blob and quietly blow the storage allowance.
    raise ImageRejected(
        "That image is too detailed to process. Try a smaller or simpler image."
    )
