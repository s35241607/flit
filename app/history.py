"""Local conversation history: one JSON object per finished turn, in monthly
JSON Lines files under <data_dir>/history/. Nothing leaves the machine.

A record is {conv, preset, presetName, model, ts, user, assistant, attachments}, where
`ts` is epoch milliseconds and `attachments` holds file names only (never contents).
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from cut_short import CUT_KINDS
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


# What the list of recent conversations needs from one month file, kept by
# (path, size, mtime_ns) so opening the list does not parse the month again: each
# conversation's newest turn as a list row, and (ts, title) of its first turn in that
# month. One short row per conversation; a turn's text is never kept here.
_MonthSummary = tuple[dict[str, dict[str, Any]], dict[str, tuple[int, str]]]
_month_summary_cache: dict[tuple[str, int, int], _MonthSummary] = {}
_MONTH_CACHE_MAX = 36
# A conversation's first turn as (ts, title), once every month that can hold it has
# been looked at: a turn saved later never changes it, so a row's title is looked up
# once. A delete, purge or trim forgets all of them.
_first_turn_cache: dict[str, tuple[int, str]] = {}
_FIRST_TURN_CACHE_MAX = 4000
_first_turn_dir = ""  # the history folder those belong to (FLIT_DATA_DIR can change)


def _first_turns_known(folder: Path) -> dict[str, tuple[int, str]]:
    """The first turns known for the conversations in `folder`. Hold _lock."""
    global _first_turn_dir
    if _first_turn_dir != str(folder):
        _first_turn_cache.clear()
        _first_turn_dir = str(folder)
    return _first_turn_cache


def _invalidate_cache() -> None:
    """Forget every summary and every first turn (turns were removed). Hold _lock."""
    _month_summary_cache.clear()
    _first_turn_cache.clear()


def _add_to_summary(path: Path, before: tuple[str, int, int] | None, line: bytes) -> None:
    """Carry the summary of `path` over the `line` just added to it, so the list shown
    after every turn does not parse the whole month again (18 ms at 300 turns, 98 ms at
    3000). `before` is the file as it was. Gives what scanning the file again would
    (test_an_added_turn_leaves_the_summary_a_new_scan_gives). Hold _lock."""
    kept = _month_summary_cache.get(before) if before is not None else None
    name = str(path)
    for key in [key for key in _month_summary_cache if key[0] == name]:
        del _month_summary_cache[key]
    after = _file_sig(path)
    # Written to by someone else too: the next list reads it.
    if kept is None or before is None or after is None or after[1] != before[1] + len(line):
        return
    rec = _parse(line.decode("utf-8"))
    if rec is None:
        return
    conv, ts = rec["conv"], int(rec["ts"])
    newest, oldest = kept
    # First in the dict, as in a scan from the last line back: the list keeps that order
    # for turns of the same millisecond.
    row = newest.get(conv)
    if row is None or ts >= int(row.get("ts") or 0):
        row = _row(rec, "")
    first = oldest.get(conv)
    if first is None or ts < first[0]:
        first = (ts, _title(rec["user"]))
    _month_summary_cache[after] = (
        {conv: row, **{c: r for c, r in newest.items() if c != conv}},
        {conv: first, **{c: f for c, f in oldest.items() if c != conv}},
    )


def _file_sig(path: Path) -> tuple[str, int, int] | None:
    try:
        st = path.stat()
        return (str(path), st.st_size, st.st_mtime_ns)
    except OSError:
        return None


MAX_TS = 4_102_444_800_000  # 2100-01-01 in ms


def _parse(line: str) -> dict[str, Any] | None:
    """One line of a month file, its fields of the type the code below relies on: a
    single damaged line must neither hide the rest nor stop the retention clean-up."""
    try:
        rec = json.loads(line)
    except ValueError:
        return None  # (a torn last line after a crash)
    if not isinstance(rec, dict) or not isinstance(rec.get("conv"), str) or not rec["conv"]:
        return None
    ts = rec.get("ts")
    if type(ts) is not int or not 0 <= ts <= MAX_TS:
        rec["ts"] = int(ts) if isinstance(ts, float) and 0 <= ts <= MAX_TS else 0
    for key in ("preset", "presetName", "model", "user", "assistant"):
        if not isinstance(rec.get(key, ""), str):
            rec[key] = ""
    for key in ("attachments", "tools"):
        if not isinstance(rec.get(key, []), list):
            rec[key] = []
    if "incomplete" in rec and not (isinstance(rec["incomplete"], str) and rec["incomplete"] in CUT_KINDS):
        del rec["incomplete"]
    return rec


def _read(path: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    try:
        with path.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                rec = _parse(line)
                if rec is not None:
                    records.append(rec)
    except OSError:
        pass
    return records


def _rewrite(path: Path, records: list[dict[str, Any]]) -> None:
    if not records:
        path.unlink(missing_ok=True)
        return
    tmp = path.with_name(f"{path.stem}.{threading.get_ident()}.tmp")
    try:
        tmp.write_text(
            "".join(json.dumps(r, ensure_ascii=False) + "\n" for r in records), encoding="utf-8", errors="replace"
        )
        tmp.replace(path)
    except OSError:
        tmp.unlink(missing_ok=True)
        raise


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


# The month file as the last append() left it: whole, so its end needs no look (opening a
# file just written for reading costs 6 ms, the virus scanner reads it first).
_last_append: tuple[str, int, int] | None = None


def _ends_mid_line(path: Path) -> bool:
    """True when a crash cut the last line short: a turn added to it would be lost with it."""
    with path.open("rb") as fh:
        if not fh.seek(0, os.SEEK_END):
            return False
        fh.seek(-1, os.SEEK_END)
        return fh.read(1) != b"\n"


def append(record: dict[str, Any]) -> bool:
    global _last_append
    conv = str(record.get("conv") or "").strip()
    assistant = _clip(record.get("assistant"))
    if not conv or not assistant.strip():
        return False
    ts = record.get("ts")
    ts = int(ts) if isinstance(ts, (int, float)) and 0 < ts <= MAX_TS else int(time.time() * 1000)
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
    incomplete = str(record.get("incomplete") or "")
    if incomplete in CUT_KINDS:  # why the API cut the reply short
        clean["incomplete"] = incomplete
    tools = _tools(record.get("tools"))
    if tools:
        clean["tools"] = tools
    folder = history_dir()
    path = folder / f"{datetime.fromtimestamp(ts / 1000):%Y-%m}.jsonl"
    with _lock:
        before = _file_sig(path)
        # Half an emoji (text cut in the page or by another program) must not lose the turn.
        line = (json.dumps(clean, ensure_ascii=False) + os.linesep).encode("utf-8", "replace")
        if before is not None and before != _last_append and _ends_mid_line(path):
            line = os.linesep.encode() + line
        with path.open("ab") as fh:
            fh.write(line)
        _last_append = _file_sig(path)
        _add_to_summary(path, before, line)
        known = _first_turns_known(folder)
        if clean["conv"] in known and ts < known[clean["conv"]][0]:
            del known[clean["conv"]]  # (a turn dated before the first one)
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


def _read_bytes(path: Path) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        return b""


def _decode(raw: bytes) -> str:
    """A month file's bytes as text-mode reading gives them (universal newlines: the
    files are written in text mode, so on Windows every line ends in \\r\\n)."""
    text = raw.decode("utf-8", errors="replace")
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


def _title(user: str) -> str:
    """A turn's question as a row title ("" for a turn that had only attachments)."""
    return _snippet(user, "")[:80]


def _row(rec: dict[str, Any], q: str) -> dict[str, Any]:
    """One list row for a turn, titled by its own question (search() puts the
    conversation's first question there once it knows it)."""
    user = str(rec.get("user") or "")
    hit_in_user = bool(q) and q in user.lower()
    return {
        "conv": rec["conv"],
        "preset": rec.get("preset", ""),
        "presetName": rec.get("presetName", ""),
        "model": rec.get("model", ""),
        "ts": rec.get("ts", 0),
        "title": _title(user),
        "snippet": _snippet(user if hit_in_user else str(rec.get("assistant") or ""), q),
    }


def _summarize_month(path: Path, gen: int | None) -> _MonthSummary | None:
    """One month as (newest row by conversation, (ts, title) of its first turn there),
    from the cache when the file has not changed. None when a newer search started
    meanwhile (a partial scan is never kept). Hold _lock."""
    sig = _file_sig(path)
    if sig is not None and sig in _month_summary_cache:
        return _month_summary_cache[sig]
    lines = _decode(_read_bytes(path)).split("\n")
    newest: dict[str, dict[str, Any]] = {}
    oldest: dict[str, tuple[int, str]] = {}
    for k in range(len(lines) - 1, -1, -1):
        if k % _CHECK_EVERY == 0 and _superseded(gen):
            return None
        line = lines[k]
        if not line:
            continue
        rec = _parse(line)
        if rec is None:
            continue
        conv = rec["conv"]
        ts = int(rec.get("ts") or 0)
        prev = newest.get(conv)
        if prev is None or ts > int(prev.get("ts") or 0):
            newest[conv] = rec
        first = oldest.get(conv)
        if first is None or ts <= first[0]:
            oldest[conv] = (ts, str(rec.get("user") or ""))
    del lines
    # Rows only from here on: the turns' text is not kept.
    summary: _MonthSummary = (
        {conv: _row(rec, "") for conv, rec in newest.items()},
        {conv: (ts, _title(user)) for conv, (ts, user) in oldest.items()},
    )
    if sig is not None:
        if len(_month_summary_cache) >= _MONTH_CACHE_MAX:
            _month_summary_cache.pop(next(iter(_month_summary_cache)))
        _month_summary_cache[sig] = summary
    return summary


def _first_turns(
    convs: set[str], first: dict[str, tuple[int, str]], paths: list[Path], gen: int | None
) -> bool:
    """Lower `first` (conversation -> (ts, title) of its earliest turn found so far) with
    earlier turns in `paths`: the turn a list row is titled by may match no query, or
    sit in a month the search never reached. A month whose summary is kept costs a
    lookup; otherwise only lines naming one of the ids are parsed, and months from
    before an id was made are not read. False when a newer search started. Hold _lock."""
    needles = {c: json.dumps(c, ensure_ascii=False) for c in convs}
    raw_needles = {c: needles[c].encode("utf-8", "surrogatepass") for c in convs}
    since = {c: _oldest_month(c) for c in convs}
    for path in paths:
        if _superseded(gen):
            return False
        dated = bool(_MONTH_RE.fullmatch(path.stem))
        wanted = [c for c in convs if not (since[c] and dated and path.stem < since[c])]  # type: ignore[operator]
        if not wanted:
            continue
        sig = _file_sig(path)
        kept = _month_summary_cache.get(sig) if sig is not None else None
        if kept is not None:
            for c in wanted:
                entry = kept[1].get(c)
                if entry is not None and (c not in first or entry[0] < first[c][0]):
                    first[c] = entry
            continue
        raw = _read_bytes(path)
        hits = [c for c in wanted if raw_needles[c] in raw]
        if not hits:
            continue
        found: dict[str, tuple[int, str]] = {}
        for k, line in enumerate(_decode(raw).split("\n")):
            if k % _CHECK_EVERY == 0 and _superseded(gen):
                return False
            if not line or not any(needles[c] in line for c in hits):
                continue
            rec = _parse(line)
            if rec is None or rec["conv"] not in hits:
                continue
            ts = int(rec.get("ts") or 0)
            cur = found.get(rec["conv"])
            if cur is None or ts < cur[0]:
                found[rec["conv"]] = (ts, str(rec.get("user") or ""))
        for c, (ts, user) in found.items():
            if c not in first or ts < first[c][0]:
                first[c] = (ts, _title(user))
    return True


def search(query: str = "", limit: int = 50, supersede: bool = True) -> list[dict[str, Any]]:
    """Newest conversations first, one row per conversation: its latest turn that
    matches `query` (case-insensitive substring of question, answer or preset name),
    titled by the conversation's first question (what the window's title bar shows).
    An empty query lists the most recent conversations.

    Files and lines are read newest first and reading stops once `limit` conversations
    are found, so the common case (the newest few) never parses old months. A month
    that cannot contain the query is skipped whole, and the list of recent
    conversations comes from a kept summary of each month while its file is unchanged.
    Returns [] when a newer search started meanwhile (the page discards an older result
    anyway). With `supersede=False` it neither stops another search nor is stopped by
    one (the "resume a conversation" list, which no keystroke replaces)."""
    # Before waiting for _lock, so a running scan stops for this one.
    gen = _next_search() if supersede else None
    q = (query or "").strip().lower()
    limit = max(1, min(int(limit or 50), 200))
    needle = json.dumps(q, ensure_ascii=False)[1:-1] if q and not (set(q) & _UNSAFE_PREFILTER) else None
    probe = _byte_probe(needle) if needle is not None else None
    with _lock:
        files = _month_files_newest_first()
        if q:
            found = _search_matches(files, q, needle, probe, limit, gen)
        else:
            found = _search_recent(files, limit, gen)
        if found is None or _superseded(gen):
            return []
        rows, first, title_paths = found
        convs = {row["conv"] for row in rows}
        known = _first_turns_known(history_dir())
        unknown = convs - known.keys()
        if unknown and title_paths and not _first_turns(unknown, first, title_paths, gen):
            return []
        # Every month that can hold an earlier turn of these has now been looked at.
        if len(known) + len(unknown) > _FIRST_TURN_CACHE_MAX:
            known.clear()
        for conv in convs:
            if conv not in unknown and conv in known:
                first[conv] = known[conv]
            elif conv in first:
                known[conv] = first[conv]
    for row in rows:
        entry = first.get(row["conv"])
        if entry is not None:
            row["title"] = entry[1]
        row["title"] = row["title"] or "（附件）"
    return rows


_Found = tuple[list[dict[str, Any]], dict[str, tuple[int, str]], list[Path]]


def _newest_rows(best: dict[str, dict[str, Any]], limit: int) -> list[dict[str, Any]]:
    return sorted(best.values(), key=lambda r: int(r.get("ts") or 0), reverse=True)[:limit]


def _search_recent(files: list[Path], limit: int, gen: int | None) -> _Found | None:
    """The most recent conversations, from the month summaries. Returns the rows, the
    first turns known so far and the months that may hold earlier ones."""
    best: dict[str, dict[str, Any]] = {}
    first: dict[str, tuple[int, str]] = {}
    rest: list[Path] = []
    for idx, path in enumerate(files):
        if _superseded(gen):
            return None
        summary = _summarize_month(path, gen)
        if summary is None:
            return None
        newest, oldest = summary
        for conv, row in newest.items():
            prev = best.get(conv)
            if prev is None or int(row.get("ts") or 0) > int(prev.get("ts") or 0):
                best[conv] = row
        for conv, entry in oldest.items():
            if conv not in first or entry[0] < first[conv][0]:
                first[conv] = entry
        if len(best) >= limit:
            rest = files[idx + 1 :]  # older months can only add older conversations
            break
    rows = [dict(row) for row in _newest_rows(best, limit)]  # copies: the kept rows stay as they are
    return rows, first, rest


def _search_matches(
    files: list[Path], q: str, needle: str | None, probe: tuple[bytes, bool, list[bytes]] | None,
    limit: int, gen: int | None,
) -> _Found | None:
    """Each conversation's newest turn that matches `q`. A conversation's first turn
    may not match, so every month can still hold it."""
    best: dict[str, dict[str, Any]] = {}  # conv -> its newest matching turn
    for path in files:
        if _superseded(gen):
            return None
        month = _month_lines(_read_bytes(path), needle, probe)
        if month is None:
            continue
        lines, low_lines = month
        for k in range(len(lines) - 1, -1, -1):
            if k % _CHECK_EVERY == 0 and _superseded(gen):
                return None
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
            if q not in user.lower() and q not in assistant.lower() and q not in str(rec.get("presetName") or "").lower():
                continue
            prev = best.get(rec["conv"])
            if prev is None or int(rec.get("ts") or 0) > int(prev.get("ts") or 0):
                best[rec["conv"]] = rec
        del month, lines, low_lines
        if len(best) >= limit:
            break  # older months can only add older conversations
    return [_row(rec, q) for rec in _newest_rows(best, limit)], {}, files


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
    # Collected newest first; turned round so that turns saved in the same millisecond
    # keep the order they were saved in (the sort is stable).
    turns.reverse()
    return sorted(turns, key=lambda r: r.get("ts", 0))


def delete(conv: str) -> int:
    """Delete one conversation, or everything with conv == "all". Returns turns removed."""
    removed = 0
    is_all = conv == "all"
    raw_needle = b"" if is_all else json.dumps(conv, ensure_ascii=False).encode("utf-8", "surrogatepass")
    oldest = None if is_all else _oldest_month(conv)
    with _lock:
        for path in _month_files_newest_first():
            if is_all:
                raw = _read_bytes(path)
                removed += sum(1 for ln in raw.splitlines() if ln.strip())
                path.unlink(missing_ok=True)
                continue
            if oldest and _MONTH_RE.fullmatch(path.stem) and path.stem < oldest:
                continue
            raw = _read_bytes(path)
            if raw_needle and raw_needle not in raw:
                continue
            records = _read(path)
            keep = [r for r in records if r["conv"] != conv]
            if len(keep) != len(records):
                removed += len(records) - len(keep)
                _rewrite(path, keep)
        if removed:
            _invalidate_cache()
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
                raw = _read_bytes(path)
                removed += sum(1 for ln in raw.splitlines() if ln.strip())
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
        if removed:
            _invalidate_cache()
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


def maintain_async(retention_days: int) -> None:
    """Run periodic maintenance in the background so append_history never stalls."""
    now = time.monotonic()
    if _last_maintenance and now - _last_maintenance < MAINTENANCE_INTERVAL_S:
        return
    threading.Thread(
        target=maintain, args=(retention_days, False), daemon=True, name="HistoryMaintain"
    ).start()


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
            _invalidate_cache()
    if removed:
        log.info("history: purged %d turns older than %d days", removed, days)
    return removed
