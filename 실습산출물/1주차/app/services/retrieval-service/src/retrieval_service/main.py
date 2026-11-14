"""uvicorn 진입점: `uvicorn retrieval_service.main:app --host 0.0.0.0 --port 8091`."""
from .app import create_app
from .config import Settings
from .logging_setup import configure_logging

configure_logging(Settings.from_env().log_level)
app = create_app()
