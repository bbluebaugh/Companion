"""Shared library for the Companion microservices (config + audio helpers)."""

from companion.config import REPO_ROOT, Settings, get_settings

__all__ = ["REPO_ROOT", "Settings", "get_settings"]
