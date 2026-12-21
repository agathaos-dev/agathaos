"""ASGI entry point: the application object."""

from src.app.urls import ROUTES

application = dict(ROUTES)
