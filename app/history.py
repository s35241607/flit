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
from datetime import datetime, timezone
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


MAX_TOOL_RECORDS = 60
TOOL_KINDS = ("command", "read", "find", "grep", "write", "edit", "search", "other")
TOOL_STATUSES = ("done", "failed", "denied", "blocked", "expired", "cancelled", "running", "asking")


def _tools(value: Any) -> list[dict[str, str]]:
    """What a turn with computer access did (agy_bridge.turn_tools): kind, tool name,
    one-line summary and outcome, kept with the conversation on this machine."""
    if not isinstance(value, list):
        return []
    out: list[dict[str, str]] = []
    for item in value[:MAX_TOOL_RECORDS]:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "")
        status = str(item.get("status") or "")
        out.append({
            "kind": kind if kind in TOOL_KINDS else "other",
            "tool": str(item.get("tool") or "")[:40],
            "summary": str(item.get("summary") or "")[:200],
            "status": status if status in TOOL_STATUSES else "done",
        })
    return out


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
    tools = _tools(record.get("tools"))
    if tools:
        clean["tools"] = tools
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


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


def _decode(raw: bytes) -> str:
    """A month file's bytes as text-mode reading gives them (universal newlines: the
    files are written in text mode, so on Windows every line ends in \\r\\n)."""
    text = raw.decode("utf-8")
    if "\r" in text:
        text = text.replace("\r\n", "\n").replace("\r", "\n")
    return text


# The scan tests a record's raw JSON line before paying for json.loads. The needle is
# the query as json.dumps writes it (it escapes '"', '\\' and control characters one
# character at a time, and lowercasing leaves those escapes as they are), so a field
# that contains the query puts the needle in the lowercased line. Sigma lowercases by
# context, which can differ between a field and the line: queries with it parse every line.
_UNSAFE_PREFILTER = set("\u03a3\u03c3\u03c2")
# Non-ASCII characters whose lowercase contains an ASCII letter (U+0130 -> i + U+0307,
# KELVIN SIGN -> k). Checked over every code point in test_history.
_ASCII_FROM_NON_ASCII = (("i", "\u0130".encode()), ("k", "\u212a".encode()))
# A newer search() makes an older one still scanning give up: the page shows only the
# newest result. Checked before each file and every _CHECK_EVERY lines.
_search_gen = 0
_search_gen_lock = threading.Lock()
_CHECK_EVERY = 2048


def _next_search() -> int:
    global _search_gen
    with _search_gen_lock:
        _search_gen += 1
        return _search_gen


def _superseded(gen: int | None) -> bool:
    return gen is not None and _search_gen != gen


def _caseless(ch: str) -> bool:
    """str.lower() keeps ch and makes it from no other character (U+0307 also comes
    from U+0130), so text contains ch exactly where its lowercase does. Checked over
    every code point in test_history."""
    return ch.lower() == ch == ch.upper() and ch != "\u0307"


def _byte_probe(needle: str) -> tuple[bytes, bool, list[bytes]] | None:
    """A test on a file's raw bytes that rules a month out without decoding or
    lowercasing it: the needle's longest run of ASCII and caseless characters (all of
    it for CJK, ASCII or a mix), searched in the ASCII-lowered bytes when it has
    letters. None when the needle has no such run (the file is decoded and lowercased)."""
    start = best_start = best_len = 0
    for i, ch in enumerate(needle):
        if not (ch < "\x80" or _caseless(ch)):
            start = i + 1
        elif i + 1 - start > best_len:
            best_start, best_len = start, i + 1 - start
    if not best_len:
        return None
    longest = needle[best_start : best_start + best_len]
    fold = any("a" <= ch <= "z" for ch in longest)
    guards = [seq for ch, seq in _ASCII_FROM_NON_ASCII if ch in longest]
    return longest.encode("utf-8", "surrogatepass"), fold, guards


def _raw_may_contain(raw: bytes, probe: tuple[bytes, bool, list[bytes]]) -> bool:
    data, fold, guards = probe
    if data in (raw.lower() if fold else raw):
        return True
    return any(seq in raw for seq in guards)  # lowercased, these could still match


def _month_lines(
    raw: bytes, needle: str | None, probe: tuple[bytes, bool, list[bytes]] | None
) -> tuple[list[str], list[str] | None] | None:
    """One month file split into lines (as text-mode reading splits them, without the
    "\\n") and, with a needle, the same lines lowercased, index for index. None when no
    line can contain the needle."""
    if needle is None:
        return _decode(raw).split("\n"), None
    if probe is not None and not _raw_may_contain(raw, probe):
        return None
    text = _decode(raw)
    lowered = text.lower()
    if needle not in lowered:
        return None
    lines = text.split("\n")
    del text
    # str.lower() never adds or removes "\n" (it may change line lengths, so only line
    # numbers carry over between the two, never character offsets).
    low_lines = lowered.split("\n")
    del lowered
    if len(low_lines) != len(lines):  # never expected; stay correct anyway
        low_lines = [line.lower() for line in lines]
    return lines, low_lines


def search(query: str = "", limit: int = 50, supersede: bool = True) -> list[dict[str, Any]]:
    """Newest conversations first, one row per conversation: its latest turn that
    matches `query` (case-insensitive substring of question, answer or preset name).
    An empty query lists the most recent conversations.

    Files and lines are read newest first and reading stops once `limit` conversations
    are found, so the common case (the newest few) never parses old months. A month
    that cannot contain the query is skipped whole. Returns [] when a newer search
    started meanwhile (the page discards an older result anyway). With
    `supersede=False` it neither stops another search nor is stopped by one (the
    "resume a conversation" list, which no keystroke replaces)."""
    # Before waiting for _lock, so a running scan stops for this one.
    gen = _next_search() if supersede else None
    q = (query or "").strip().lower()
    limit = max(1, min(int(limit or 50), 200))
    needle = json.dumps(q, ensure_ascii=False)[1:-1] if q and not (set(q) & _UNSAFE_PREFILTER) else None
    probe = _byte_probe(needle) if needle is not None else None
    best: dict[str, dict[str, Any]] = {}  # conv -> its newest matching turn
    with _lock:
        for path in _month_files_newest_first():
            if _superseded(gen):
                return []
            month = _month_lines(_read_bytes(path), needle, probe)
            if month is None:
                continue
            lines, low_lines = month
            for k in range(len(lines) - 1, -1, -1):
                if k % _CHECK_EVERY == 0 and _superseded(gen):
                    return []
                line = lines[k]
                if not line:
                    continue
                if low_lines is not None and needle not in low_lines[k]:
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
            del month, lines, low_lines
            if len(best) >= limit:
                break  # older months can only add older conversations
        if _superseded(gen):
            return []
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


_CONV_TIME_RE = re.compile(r"[0-9a-z]{1,12}")
_MONTH_RE = re.compile(r"[0-9]{4}-[0-9]{2}")
_CONV_TIME_MIN_MS = int(datetime(2020, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
_CONV_TIME_MAX_MS = int(datetime(2100, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)


def _oldest_month(conv: str) -> str | None:
    """The oldest month file ("YYYY-MM", local time like append()) that can hold turns
    of `conv`. The page makes ids as Date.now() in base 36, "-", random (App.vue
    newConversationId) and saves turns after that, so earlier months hold none; one
    month of margin covers clock and time-zone changes. None: scan every month."""
    head, sep, _ = conv.partition("-")
    if not sep or not _CONV_TIME_RE.fullmatch(head):
        return None
    ms = int(head, 36)
    if not _CONV_TIME_MIN_MS <= ms < _CONV_TIME_MAX_MS:
        return None
    made = datetime.fromtimestamp(ms / 1000)
    year, month = (made.year, made.month - 1) if made.month > 1 else (made.year - 1, 12)
    return f"{year:04d}-{month:02d}"


def get_conversation(conv: str) -> list[dict[str, Any]]:
    """Every turn of one conversation, oldest first. A continued conversation can span
    months, so every month from the one before its id was made is scanned (all of them
    for an id without a time); only lines naming the id are parsed."""
    conv = str(conv or "")
    if not conv:
        return []
    needle = json.dumps(conv, ensure_ascii=False)
    raw_needle = needle.encode("utf-8", "surrogatepass")  # a lone surrogate never matches
    oldest = _oldest_month(conv)
    turns: list[dict[str, Any]] = []
    with _lock:
        for path in _month_files_newest_first():
            if oldest and _MONTH_RE.fullmatch(path.stem) and path.stem < oldest:
                continue
            raw = _read_bytes(path)
            if raw_needle not in raw:
                continue
            for line in reversed(_decode(raw).split("\n")):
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
