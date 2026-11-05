"""The About Radar page.

Static content, rendered through the normal template pipeline so the header,
footer and styling match the rest of the site. The update lists live in
``app.services.whats_new`` rather than in this file or the template, because the
mobile menu also needs to know whether something is coming.
"""

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse

from app.routes.legal import CONTACT_EMAIL
from app.services.whats_new import COMING_SOON, LAST_UPDATED, RECENTLY_ADDED
from app.templates_config import templates

router = APIRouter()


@router.get("/about", response_class=HTMLResponse)
async def about(request: Request):
    return templates.TemplateResponse(
        "about.html",
        {
            "request": request,
            "recently_added": RECENTLY_ADDED,
            "coming_soon": COMING_SOON,
            "last_updated": LAST_UPDATED,
            "contact_email": CONTACT_EMAIL,
        },
    )
