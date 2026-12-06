"""Frozen-aware runtime path helpers."""

from __future__ import annotations

import sys
from pathlib import Path


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller bundle."""
    return bool(getattr(sys, "frozen", False))


def get_app_dir() -> Path:
    """Directory containing the executable (frozen) or repository root (source)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent.parent


def get_resource_dir() -> Path:
    """Directory containing bundled read-only assets."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", Path(sys.executable).resolve().parent))
    return Path(__file__).resolve().parent.parent.parent


def get_config_path() -> Path:
    return get_app_dir() / "config.json"


def get_history_path() -> Path:
    return get_app_dir() / "history.json"


def get_log_dir() -> Path:
    return get_app_dir() / "logs"
