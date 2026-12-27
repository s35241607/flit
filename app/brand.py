"""Flit's name and every identifier derived from it, in one place.

These decide where Flit keeps its data and which running copy counts as "the" instance:
changing one after release strands settings or lets two copies run. The legacy values
are what the Antigravity plugin build ("Antigravity Quick Chat") used; Flit reads them
once to move a user's data over (storage.migrate_legacy_data) and to retire the old
login entry (hotkey.retire_legacy_startup)."""

from __future__ import annotations

import os
from pathlib import Path

APP_NAME = "Flit"
APP_VERSION = "2.0.0"
# Taskbar grouping and pinning; the Start menu shortcut carries the same name.
APP_USER_MODEL_ID = "Flit.Desktop"
# Held by the launcher (or by app.py when it runs on its own): one Flit per session.
MUTEX_NAME = "Local\\FlitSingleton"
# A second launch sets this event; the running copy shows its window.
SHOW_EVENT_NAME = "Local\\FlitShowEvent"

# Data: %LOCALAPPDATA%\Flit. FLIT_DATA_DIR overrides it (tests, portable runs).
DATA_DIR_ENV = "FLIT_DATA_DIR"
DATA_DIR_NAME = "Flit"
# Program files from install.ps1: %LOCALAPPDATA%\Programs\Flit.
INSTALL_DIR_NAME = "Flit"
# Startup folder entry for "launch at login".
STARTUP_SCRIPT = "Flit.vbs"

LEGACY_STARTUP_SCRIPT = "AntigravityQuickChat.vbs"


def local_appdata() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local"))


def data_dir_path() -> Path:
    """%LOCALAPPDATA%\\Flit, or FLIT_DATA_DIR when set. Not created here."""
    env_dir = os.environ.get(DATA_DIR_ENV)
    return Path(env_dir) if env_dir else local_appdata() / DATA_DIR_NAME


def get_data_dir() -> Path:
    base = data_dir_path()
    base.mkdir(parents=True, exist_ok=True)
    return base


def legacy_data_dir() -> Path:
    """Where the Antigravity plugin build kept settings, history and plugins."""
    return Path.home() / ".gemini" / "antigravity" / "sidecar_data" / "quick-chat" / "quick-chat" / "data"
