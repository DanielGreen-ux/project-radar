"""Trust pages: Terms, Privacy, and the corrections/disputes route.

Static content, rendered through the normal template pipeline so the header,
footer and styling match the rest of the site. Kept as a constant so the three
pages cannot drift apart on their "last updated" date.
"""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.templates_config import templates

router = APIRouter()

# Bump this whenever any of the three documents changes materially.
LAST_UPDATED = "23 October 2026"

CONTACT_EMAIL = "radar.complaints@gmail.com"


@router.get("/terms", response_class=HTMLResponse)
async def terms(request: Request):
    return templates.TemplateResponse(
        "legal/terms.html",
        {"request": request, "last_updated": LAST_UPDATED},
    )


@router.get("/privacy", response_class=HTMLResponse)
async def privacy(request: Request):
    return templates.TemplateResponse(
        "legal/privacy.html",
        {"request": request, "last_updated": LAST_UPDATED},
    )


@router.get("/dispute", response_class=HTMLResponse)
async def dispute(request: Request):
    return templates.TemplateResponse(
        "legal/dispute.html",
        {"request": request, "last_updated": LAST_UPDATED},
    )


@router.get("/how-radar-works", response_class=HTMLResponse)
async def how_radar_works(request: Request):
    """The explanatory page behind the automated checks.

    Every claim here describes what app/services/analyzer actually does. If the
    analyzer changes, this page changes with it.
    """
    return templates.TemplateResponse(
        "legal/how_radar_works.html",
        {"request": request},
    )
