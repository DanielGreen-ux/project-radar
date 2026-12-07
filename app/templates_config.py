from fastapi.templating import Jinja2Templates
from jinja2 import pass_context

from app.config import settings
from app.services.csrf import generate_csrf_token
from app.services.times import relative_time
from app.services.whats_new import has_upcoming_update


def _account_context(request):
    return {
        "current_user": getattr(request.state, "current_user", None),
        "unread_notifications": getattr(request.state, "unread_notifications", 0),
    }


def _updates_context(request):
    """Whether to show the small "update coming" dot beside About Radar.

    Kept as a context processor rather than a variable each route passes in,
    because the header renders on every page and forgetting it on one route would
    make the indicator flicker in and out as people browse.
    """
    return {"has_upcoming_update": has_upcoming_update()}


@pass_context
def _csrf_token(context):
    request = context.get("request")
    nonce = getattr(getattr(request, "state", None), "csrf_nonce", None)
    if not nonce:
        raise RuntimeError("CSRF nonce is missing from the request context.")
    return generate_csrf_token(nonce)


templates = Jinja2Templates(
    directory="app/templates",
    context_processors=[_account_context, _updates_context],
)

# Global template variables
templates.env.globals["app_name"] = settings.app_name
templates.env.globals["settings"] = settings
# Callable from any template: {{ csrf_token() }}
templates.env.globals["csrf_token"] = _csrf_token
# Callable from any template: {{ relative_time(dt) }}
templates.env.globals["relative_time"] = relative_time
# Callable from any template: {{ avatar_face(current_user.display_name) }}
# Markup, so Jinja will not escape the SVG glyph.
from app.services.avatars import avatar_face as _avatar_face
templates.env.globals["avatar_face"] = _avatar_face
from app.services.avatars import avatar_photo_url as _avatar_photo_url
templates.env.globals["avatar_photo_url"] = _avatar_photo_url