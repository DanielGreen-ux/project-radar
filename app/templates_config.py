from fastapi.templating import Jinja2Templates
from jinja2 import pass_context

from app.config import settings
from app.services.csrf import generate_csrf_token
from app.services.times import relative_time


def _account_context(request):
    return {"current_user": getattr(request.state, "current_user", None)}


@pass_context
def _csrf_token(context):
    request = context.get("request")
    nonce = getattr(getattr(request, "state", None), "csrf_nonce", None)
    if not nonce:
        raise RuntimeError("CSRF nonce is missing from the request context.")
    return generate_csrf_token(nonce)


templates = Jinja2Templates(
    directory="app/templates",
    context_processors=[_account_context],
)

# Global template variables
templates.env.globals["app_name"] = settings.app_name
templates.env.globals["settings"] = settings
# Callable from any template: {{ csrf_token() }}
templates.env.globals["csrf_token"] = _csrf_token
# Callable from any template: {{ relative_time(dt) }}
templates.env.globals["relative_time"] = relative_time