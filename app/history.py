"""Local conversation history: one JSON object per finished turn, in monthly
JSON Lines files under <data_dir>/history/. Nothing leaves the machine.

A record is {conv, preset, presetName, model, ts, user, assistant, attachments}, where
`ts` is epoch milliseconds and `attachments` holds file names only (never contents).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from storage import get_data_dir

log = logging.getLogger("flit")

_lock = threading.Lock()
MAX_FIELD_CHARS = 100_000
SNIPPET_CHARS = 160
# Hard ceiling for the whole history folder, also with 永久保留: oldest turns go first
# until it is back under TRIM_TO_BYTES.
MAX_TOTAL_BYTES = 100 * 1024 * 1024
TRIM_TO_BYTES = 80 * 1024 * 1024
# The app can run for weeks without a restart, so cleanup also runs from append().
MAINTENANCE_INTERVAL_S = 6 * 3600
_last_maintenance = 0.0


def history_dir() -> Path:
    path = get_data_dir() / "history"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _month_files_newest_first() -> list[Path]:
    return sorted(history_dir().glob("*.jsonl"), reverse=True)


def _read(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    try:
        with path.open(encoding="utf-8") as fh:
            for line in fh:
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue  # a torn last line after a crash must not hide the rest
                if isinstance(rec, dict) and rec.get("conv"):
                    records.append(rec)
    except OSError:
        pass
    return records


def _rewrite(path: Path, records: list[dict[str, Any]]) -> None:
    if not records:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_suffix(".tmp")
    tmp.write_text(
        "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8"
    )
    tmp.replace(path)


def _clip(value: Any) -> str:
    return str(value or "")[:MAX_FIELD_CHARS]


def append(record: dict[str, Any]) -> bool:
    conv = str(record.get("conv") or "").strip()
    assistant = _clip(record.get("assistant"))
    if not conv or not assistant.strip():
        return False
    ts = record.get("ts")
    ts = int(ts) if isinstance(ts, (int, float)) and ts > 0 else int(time.time() * 1000)
    attachments = record.get("attachments")
    clean = {
        "conv": conv[:80],
        "preset": str(record.get("preset") or "")[:80],
        "presetName": str(record.get("presetName") or "")[:80],
        "model": str(record.get("model") or "")[:120],
        "ts": ts,
        "user": _clip(record.get("user")),
        "assistant": assistant,
        "attachments": [str(a)[:200] for a in attachments][:20] if isinstance(attachments, list) else [],
    }
    path = history_dir() / f"{datetime.fromtimestamp(ts / 1000):%Y-%m}.jsonl"
    with _lock:
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(clean, ensure_ascii=False) + "\n")
    return True


_TAG_RE = re.compile(r"\[/?(?:MAIN|ALT|ITEM)(?:\s+lang=[A-Za-z-]+)?\]", re.I)
_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_MARK_RE = re.compile(r"```[\w-]*|[*_`#>]+")


def _plain(text: str) -> str:
    """Markdown / translation-tag source → one line of readable text for list rows."""
    text = _TAG_RE.sub(" ", text)
    text = _LINK_RE.sub(r"\1", text)
    text = _MARK_RE.sub("", text)
    return " ".join(text.split())


def _snippet(text: str, query: str) -> str:
    flat = _plain(text)
    if not query:
        return flat[:SNIPPET_CHARS]
    idx = flat.lower().find(query.lower())
    if idx < 0:
        return flat[:SNIPPET_CHARS]
    start = max(0, idx - 40)
    prefix = "…" if start else ""
    return prefix + flat[start : start + SNIPPET_CHARS]


def _parse(line: str) -> dict[str, Any] | None:
    try:
        rec = json.loads(line)
    except ValueError:
        return None  # a torn last line after a crash must not hide the rest
    return rec if isinstance(rec, dict) and rec.get("conv") else None


def _lines_newest_first(path: Path) -> list[str]:
    try:
        with path.open(encoding="utf-8") as fh:
            return fh.readlines()[::-1]
    except OSError:
        return []


# A query with none of these characters appears in a record's JSON line exactly as in
# its fields (json.dumps escapes only them; sigma lowercases by context), so the raw
# line can be tested before paying for json.loads.
_UNSAFE_PREFILTER = set('"\\\u03a3\u03c3\u03c2') | {chr(c) for c in range(0x20)}


def search(query: str = "", limit: int = 50) -> list[dict[str, Any]]:
    """Newest conversations first, one row per conversation: its latest turn that
    matches `query` (case-insensitive substring of question, answer or preset name).
    An empty query lists the most recent conversations.

    Files and lines are read newest first and reading stops once `limit` conversations
    are found, so the common case (the newest few) never parses old months."""
    q = (query or "").strip().lower()
    limit = max(1, min(int(limit or 50), 200))
    prefilter = bool(q) and not (set(q) & _UNSAFE_PREFILTER)
    best: dict[str, dict[str, Any]] = {}  # conv -> its newest matching turn
    with _lock:
        for path in _month_files_newest_first():
            for line in _lines_newest_first(path):
                if prefilter and q not in line.lower():
                    continue
                rec = _parse(line)
                if rec is None:
                    continue
                user = str(rec.get("user") or "")
                assistant = str(rec.get("assistant") or "")
                if q and q not in user.lower() and q not in assistant.lower() and q not in str(rec.get("presetName") or "").lower():
                    continue
                prev = best.get(rec["conv"])
                if prev is None or int(rec.get("ts") or 0) > int(prev.get("ts") or 0):
                    best[rec["conv"]] = rec
            if len(best) >= limit:
                break  # older months can only add older conversations
    rows: list[dict[str, Any]] = []
    for rec in sorted(best.values(), key=lambda r: int(r.get("ts") or 0), reverse=True)[:limit]:
        user = str(rec.get("user") or "")
        hit_in_user = bool(q) and q in user.lower()
        rows.append(
            {
                "conv": rec["conv"],
                "preset": rec.get("preset", ""),
                "presetName": rec.get("presetName", ""),
                "model": rec.get("model", ""),
                "ts": rec.get("ts", 0),
                "title": _snippet(user, "")[:80] or "（附件）",
                "snippet": _snippet(user if hit_in_user else str(rec.get("assistant") or ""), q),
            }
        )
    return rows


def get_conversation(conv: str) -> list[dict[str, Any]]:
    """Every turn of one conversation, oldest first. A continued conversation can span
    months, so every file is scanned; only lines naming the id are parsed."""
    conv = str(conv or "")
    if not conv:
        return []
    needle = json.dumps(conv, ensure_ascii=False)
    turns: list[dict[str, Any]] = []
    with _lock:
        for path in _month_files_newest_first():
            for line in _lines_newest_first(path):
                if needle not in line:
                    continue
                rec = _parse(line)
                if rec is not None and rec["conv"] == conv:
                    turns.append(rec)
    return sorted(turns, key=lambda r: r.get("ts", 0))


def delete(conv: str) -> int:
    """Delete one conversation, or everything with conv == "all". Returns turns removed."""
    removed = 0
    with _lock:
        for path in _month_files_newest_first():
            records = _read(path)
            keep = [] if conv == "all" else [r for r in records if r["conv"] != conv]
            if len(keep) != len(records):
                removed += len(records) - len(keep)
                _rewrite(path, keep)
    return removed


def enforce_size_cap(max_bytes: int = MAX_TOTAL_BYTES, trim_to: int = TRIM_TO_BYTES) -> int:
    """If the history folder is over `max_bytes`, drop the oldest turns until it is
    at most `trim_to`. Returns turns removed."""
    removed = 0
    with _lock:
        files = sorted(history_dir().glob("*.jsonl"))  # oldest month first
        total = sum(p.stat().st_size for p in files)
        if total <= max_bytes:
            return 0
        for path in files:
            if total <= trim_to:
                break
            size = path.stat().st_size
            if total - size >= trim_to:
                removed += len(_read(path))
                path.unlink(missing_ok=True)
                total -= size
                continue
            records = _read(path)  # file order is append order, i.e. oldest first
            keep_from = 0
            while keep_from < len(records) and total > trim_to:
                total -= len(json.dumps(records[keep_from], ensure_ascii=False).encode("utf-8")) + 1
                keep_from += 1
            removed += keep_from
            _rewrite(path, records[keep_from:])
    log.info("history: over %d MB, removed %d oldest turns", max_bytes // (1024 * 1024), removed)
    return removed


def maintain(retention_days: int, force: bool = False) -> None:
    """Retention purge + size cap, at most every MAINTENANCE_INTERVAL_S unless forced."""
    global _last_maintenance
    now = time.monotonic()
    if not force and _last_maintenance and now - _last_maintenance < MAINTENANCE_INTERVAL_S:
        return
    _last_maintenance = now
    purge_older_than(retention_days)
    enforce_size_cap()


def purge_older_than(days: int) -> int:
    """Drop turns older than `days` (0 keeps everything). Returns turns removed."""
    if days <= 0:
        return 0
    cutoff_ms = int((time.time() - days * 86400) * 1000)
    cutoff_month = f"{datetime.fromtimestamp(cutoff_ms / 1000):%Y-%m}"
    removed = 0
    with _lock:
        for path in _month_files_newest_first():
            if path.stem > cutoff_month:
                continue
            records = _read(path)
            keep = [r for r in records if int(r.get("ts") or 0) >= cutoff_ms]
            if len(keep) != len(records):
                removed += len(records) - len(keep)
                _rewrite(path, keep)
    if removed:
        log.info("history: purged %d turns older than %d days", removed, days)
    return removed
