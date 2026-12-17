"""
save_load.py - Save/load helpers for simulation snapshots.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from typing import Any, Literal, Optional

from .migrations import CURRENT_VERSION, UnsupportedSaveVersion, migrate
from ..i18n import set_locale
from ..simulation import Simulator

logger = logging.getLogger(__name__)


def save_simulation(simulator: Simulator, path: str) -> bool:
    """Write the full simulator state to a JSON file.

    Returns True on success, False on failure.
    """
    temp_path: Optional[str] = None
    try:
        payload = simulator.to_dict()
        payload["schema_version"] = CURRENT_VERSION
        directory = os.path.dirname(os.path.abspath(path)) or "."
        fd, temp_path = tempfile.mkstemp(prefix=".save-", suffix=".tmp", dir=directory, text=True)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp_path, path)
        temp_path = None
        return True
    except (OSError, TypeError, ValueError) as exc:
        logger.error("Failed to save simulation to %s: %s", path, exc)
        if temp_path is not None:
            try:
                os.unlink(temp_path)
            except OSError:
                logger.debug("Failed to remove temporary save file %s", temp_path, exc_info=True)
        return False


LoadFailure = Literal["missing", "permission", "directory", "io", "newer", "corrupted"]


def _load_failure(exc: Exception) -> LoadFailure:
    if isinstance(exc, FileNotFoundError):
        return "missing"
    if isinstance(exc, PermissionError):
        return "permission"
    if isinstance(exc, IsADirectoryError):
        return "directory"
    if isinstance(exc, OSError):
        return "io"
    if isinstance(exc, UnsupportedSaveVersion):
        return "newer"
    return "corrupted"


def load_simulation_with_reason(
    path: str,
    *,
    restore_locale: bool = True,
) -> tuple[Simulator | None, LoadFailure | None]:
    """Load a snapshot with a stable failure category.

    The default restores the save's display locale after successful hydration.
    Pass ``restore_locale=False`` to keep the caller's selected locale.
    """
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data: Any = json.load(handle)
        data = migrate(data)
        simulator = Simulator.from_dict(data)
        if restore_locale and "locale" in data:
            set_locale(data["locale"])
        return simulator, None
    except (OSError, KeyError, ValueError, TypeError, AttributeError) as exc:
        logger.debug("Failed to load simulation from %s: %s", path, exc, exc_info=True)
        return None, _load_failure(exc)


def load_simulation(path: str, *, restore_locale: bool = True) -> Optional[Simulator]:
    """Load a snapshot or return None; opt out of restoring its locale if needed."""
    simulator, reason = load_simulation_with_reason(path, restore_locale=restore_locale)
    if reason is not None:
        logger.error("Failed to load simulation from %s: %s", path, reason)
    return simulator
