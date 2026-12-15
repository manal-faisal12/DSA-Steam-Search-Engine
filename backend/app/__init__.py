"""The API layer: main.py (HTTP endpoints), schemas.py (JSON shapes) and search_service.py
(the object that holds the loaded index and runs searches).
"""
from .main import app, create_app

__all__ = ["app", "create_app"]
