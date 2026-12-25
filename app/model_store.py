"""The model lists each engine last reported (<data>/model_lists.json).

No model name is written into Flit: every list comes from its engine. This file only
remembers the answers, so the picker is full right after a start and an engine that
does not answer (offline, signed out, a slow start) keeps the models it had.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any

from storage import get_data_dir

_lock = threading.Lock()


def _path() -> Path:
    return get_data_dir() / "model_lists.json"


def _read() -> dict[str, Any]:
    try:
        data = json.loads(_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load(source: str, max_age: float | None = None, stamp: str | None = None) -> list[dict[str, Any]]:
    """The saved list of `source`; empty when there is none, when it is older than
    `max_age` seconds, or when it was saved with another `stamp`."""
    entry = _read().get(source)
    if not isinstance(entry, dict):
        return []
    try:
        saved = float(entry.get("saved") or 0)
    except (TypeError, ValueError):
        return []
    # A saved time in the future (the clock was set back) counts as old.
    if max_age is not None and not 0 <= time.time() - saved < max_age:
        return []
    if stamp is not None and entry.get("stamp") != stamp:
        return []
    models = entry.get("models")
    if not isinstance(models, list):
        return []
    return [m for m in models if isinstance(m, dict) and m.get("slug") and m.get("label")]


def save(source: str, models: list[dict[str, Any]], stamp: str = "") -> None:
    with _lock:
        data = _read()
        data[source] = {"saved": time.time(), "stamp": stamp, "models": models}
        path = _path()
        tmp = path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, path)
            # The one-engine cache this file replaced.
            path.with_name("claude_code_models.json").unlink(missing_ok=True)
        except OSError:
            pass
