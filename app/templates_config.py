from fastapi.templating import Jinja2Templates
from app.config import settings
from app.services.csrf import generate_csrf_token

templates = Jinja2Templates(directory="app/templates")

# Global template variables
templates.env.globals["app_name"] = settings.app_name
templates.env.globals["settings"] = settings
# Callable from any template: {{ csrf_token() }}
templates.env.globals["csrf_token"] = generate_csrf_token