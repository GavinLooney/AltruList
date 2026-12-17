"""Local web app and embeddable chat widget for Truly (stdlib only, no extra dependencies)."""

from .app import WebApp, WebConfig
from .branding import Branding

__all__ = ["Branding", "WebApp", "WebConfig"]
