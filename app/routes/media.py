"""Public delivery of reviewed submission images.

The storage object itself is never public. This route is the only way a
submitter's image reaches a browser, and it refuses anything that has not been
approved by a human.

Responses are immutable and long-cached at the edge: an approved image is never
edited in place (a replacement is a new attachment row), so the cache can be
aggressive without risking a stale image under a live listing.
"""

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlmodel.ext.asyncio.session import AsyncSession

from app.database import get_session
from app.models.submission_attachment import AttachmentStatus, SubmissionAttachment
from app.services.image_store import StorageError, get_image

router = APIRouter()


@router.get("/media/{attachment_id}")
async def submission_image(
    attachment_id: int,
    session: AsyncSession = Depends(get_session),
) -> Response:
    attachment = await session.get(SubmissionAttachment, attachment_id)

    # A pending or rejected image is indistinguishable from a missing one, on
    # purpose: the response must not reveal that an unreviewed upload exists.
    if attachment is None or attachment.status is not AttachmentStatus.APPROVED:
        raise HTTPException(status_code=404, detail="Not found")

    try:
        data = await get_image(attachment.object_key)
    except StorageError:
        # Misconfiguration is ours, not the visitor's, and must not be echoed.
        raise HTTPException(status_code=404, detail="Not found") from None

    if data is None:
        raise HTTPException(status_code=404, detail="Not found")

    return Response(
        content=data,
        media_type=attachment.mime,
        headers={
            "Cache-Control": "public, s-maxage=31536000, stale-while-revalidate=86400, immutable",
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": "inline",
            # The bytes are a re-encoded raster image; no script or markup can
            # survive that, and the sandbox keeps it that way if it ever could.
            "Content-Security-Policy": "default-src 'none'; sandbox",
        },
    )
