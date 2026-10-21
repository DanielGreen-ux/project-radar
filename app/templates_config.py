from fastapi.templating import Jinja2Templates
from app.config import settings

templates = Jinja2Templates(directory="app/templates")

# Global template variables
templates.env.globals["app_name"] = settings.app_name
templates.env.globals["settings"] = settings