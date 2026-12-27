from __future__ import annotations

import base64
import json
import re
import logging
import os
import secrets
import shutil
import subprocess
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Callable

from engines import (
    ENGINE_AGY,
    ENGINE_CLAUDE_API,
    ENGINE_CLAUDE_CODE,
    ENGINE_CODEX,
    ENGINE_GEMINI_API,
    MAX_WEB_SEARCHES_PER_TURN,
    NO_CAPS,
    SessionCaps,
    claude_api_limits,
    claude_code_command,
    claude_code_supports_computer,
    claude_code_supports_web_search,
    claude_code_tools,
    claude_code_user_envelope,
    codex_command,
    find_claude_executable,
    find_codex_executable,
    friendly_claude_code_error,
    friendly_codex_error,
    parse_codex_line,
    record_claude_rate_limit,
    split_effort,
    split_engine,
    web_search_links,
    web_search_outcome,
)
import job_guard
import model_store
import tool_policy
from cut_short import CUT_KINDS, claude_cut, cut_note, gemini_cut
from storage import get_scratch_dir, whole_text

log = logging.getLogger("flit")

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
STARTF_USESHOWWINDOW = getattr(subprocess, "STARTF_USESHOWWINDOW", 0x00000001)


def _hidden_startupinfo() -> subprocess.STARTUPINFO | None:
    """Return a STARTUPINFO that hides any console window and avoids focus stealing."""
    if not hasattr(subprocess, "STARTUPINFO"):
        return None
    si = subprocess.STARTUPINFO()
    si.dwFlags |= STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE
    return si


def find_agy_executable() -> str | None:
    found = shutil.which("agy")
    if found:
        return found
    candidate = Path.home() / "AppData" / "Local" / "agy" / "bin" / "agy.exe"
    if candidate.exists():
        return str(candidate)
    return None


AGY_CLI_DIR = Path.home() / ".gemini" / "antigravity-cli"
AGY_UPDATE_STAMP = "last_check.timestamp"
SELF_UPDATE_INTERVAL_S = 6 * 3600
_self_update_lock = threading.Lock()


def suppress_agy_auto_update() -> None:
    """Keep agy's own auto-updater on its "checked recently" fast path.

    When agy's last update check is older than 15 minutes it spawns a
    background ``agy`` updater in a NEW console. That bypasses our
    CREATE_NO_WINDOW, so Windows Terminal (the default console host) flashes a
    black "Terminal" window and steals focus. Refreshing the stamp's mtime right
    before every spawn keeps agy from doing that; ``update_agy_async`` runs the
    update check ourselves, hidden, instead.
    """
    stamp = AGY_CLI_DIR / AGY_UPDATE_STAMP
    try:
        if AGY_CLI_DIR.is_dir():
            stamp.touch(exist_ok=True)
    except OSError:
        pass


def update_agy_async() -> None:
    """Run ``agy update`` hidden in the background, at most every 6 hours."""
    agy = find_agy_executable()
    if not agy or not AGY_CLI_DIR.is_dir():
        return
    marker = AGY_CLI_DIR / "flit_update.timestamp"
    try:
        if time.time() - marker.stat().st_mtime < SELF_UPDATE_INTERVAL_S:
            return
    except OSError:
        pass

    def _run() -> None:
        if not _self_update_lock.acquire(blocking=False):
            return
        try:
            marker.touch(exist_ok=True)
            res = subprocess.run(
                [agy, "update"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
                stdin=subprocess.DEVNULL,
                creationflags=CREATE_NO_WINDOW,
                startupinfo=_hidden_startupinfo(),
            )
            tail = (res.stdout or res.stderr or "").strip().splitlines()
            log.info("agy update (hidden) rc=%s: %s", res.returncode, tail[-1] if tail else "")
        except Exception as exc:
            log.info("agy update (hidden) failed: %s", exc)
        finally:
            suppress_agy_auto_update()
            _self_update_lock.release()

    threading.Thread(target=_run, daemon=True, name="FlitAgyUpdate").start()


def fetch_available_models() -> list[dict[str, str]]:
    """agy's model list, or the one it gave last when it does not answer; empty without
    the agy CLI (Flit then offers the other engines)."""
    agy = find_agy_executable()
    if not agy:
        return []
    try:
        suppress_agy_auto_update()
        res = subprocess.run(
            [agy, "models"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=12,
            creationflags=CREATE_NO_WINDOW,
            startupinfo=_hidden_startupinfo(),
        )
        models: list[dict[str, str]] = []
        if res.returncode != 0:
            return model_store.load(ENGINE_AGY)
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line or "\t" not in line:
                continue
            slug, label = line.split("\t", 1)
            slug = slug.strip()
            label = label.strip()
            if slug and label and not slug.startswith("Fetching"):
                models.append({"slug": slug, "label": label, "engine": ENGINE_AGY})
        if not models:
            return model_store.load(ENGINE_AGY)
        model_store.save(ENGINE_AGY, models)
        return models
    except Exception:
        return model_store.load(ENGINE_AGY)


def fetch_model_quota() -> list[dict[str, Any]]:
    agy = find_agy_executable()
    if not agy:
        return []
    try:
        suppress_agy_auto_update()
        res = subprocess.run(
            [agy, "usage", "--json"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=12,
            creationflags=CREATE_NO_WINDOW,
            startupinfo=_hidden_startupinfo(),
        )
        if res.returncode != 0 or not res.stdout.strip():
            return []
        data = json.loads(res.stdout.strip())
        groups = (((data.get("command") or {}).get("data") or {}).get("groups")) or []
        parsed: list[dict[str, Any]] = []
        for g in groups:
            buckets = []
            for b in g.get("buckets") or []:
                frac = b.get("remaining_fraction")
                pct = int(round(float(frac) * 100)) if frac is not None else None
                buckets.append(
                    {
                        "id": b.get("id", ""),
                        "name": b.get("name", ""),
                        "window": b.get("window", ""),
                        "percent": pct,
                        "resetTime": b.get("reset_time", ""),
                        "description": b.get("description", ""),
                    }
                )
            parsed.append(
                {
                    "name": g.get("name", ""),
                    "description": g.get("description", ""),
                    "buckets": buckets,
                }
            )
        return parsed
    except Exception:
        return []


def clean_conversation_async(conversation_id: str | None) -> None:
    if not conversation_id:
        return
    agy = find_agy_executable()
    if not agy:
        return

    def _run() -> None:
        try:
            suppress_agy_auto_update()
            subprocess.run(
                [agy, "conversations", "clean", "--yes", conversation_id],
                capture_output=True,
                timeout=15,
                creationflags=CREATE_NO_WINDOW,
                startupinfo=_hidden_startupinfo(),
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True, name="FlitClean").start()


def _parse_data_url(data_url: str) -> tuple[str, bytes] | None:
    if not data_url.startswith("data:") or ";base64," not in data_url:
        return None
    header, b64 = data_url.split(";base64,", 1)
    mime = header[5:].strip() or "image/png"
    try:
        return mime, base64.b64decode(b64)
    except Exception:
        return None


# Attachment kinds the agy CLI's view_file can read (verified: text / PDF /
# audio / video are passed to the model; Office binaries are rejected).
ATTACHMENT_KIND_LABELS = {
    "image": "圖片",
    "pdf": "PDF",
    "audio": "音訊",
    "video": "影片",
    "text": "文字檔",
}


def _attachment_kind(att: dict[str, Any], mime: str) -> str:
    kind = str(att.get("kind") or "")
    if kind in ATTACHMENT_KIND_LABELS:
        return kind
    if mime.startswith("image/"):
        return "image"
    if mime == "application/pdf":
        return "pdf"
    if mime.startswith("audio/"):
        return "audio"
    if mime.startswith("video/"):
        return "video"
    return "text"


def _attachment_ext(att: dict[str, Any], mime: str) -> str:
    name = str(att.get("name") or "")
    ext = Path(name).suffix.lower().lstrip(".")
    if ext and re.fullmatch(r"[a-z0-9]{1,8}", ext):
        return ext
    if "jpeg" in mime or "jpg" in mime:
        return "jpg"
    for key in ("webp", "gif", "pdf", "mp3", "wav", "mp4", "webm"):
        if key in mime:
            return key
    return "png" if mime.startswith("image/") else "txt"


def _save_temp_attachments(attachments: list[dict[str, Any]]) -> list[tuple[Path, str, str]]:
    """Write pasted / picked attachments to the scratch dir so agy can view_file
    them. Returns (path, kind, display name) for each saved file."""
    saved: list[tuple[Path, str, str]] = []
    if not attachments:
        return saved
    scratch = get_scratch_dir()
    ts = int(time.time() * 1000)
    for idx, att in enumerate(attachments):
        parsed = _parse_data_url(str(att.get("dataUrl") or ""))
        if not parsed:
            continue
        mime, raw = parsed
        kind = _attachment_kind(att, mime)
        out_path = scratch / f"paste_{ts}_{idx}.{_attachment_ext(att, mime)}"
        out_path.write_bytes(raw)
        saved.append((out_path, kind, str(att.get("name") or out_path.name)))
    return saved


def _base64_images(attachments: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """(media type, base64) of each picture among `attachments`."""
    out: list[tuple[str, str]] = []
    for att in attachments:
        parsed = _parse_data_url(str(att.get("dataUrl") or ""))
        if parsed and parsed[0] in CLAUDE_API_IMAGE_TYPES:
            out.append((parsed[0], base64.b64encode(parsed[1]).decode("ascii")))
    return out


def _gemini_images(attachments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [{"inlineData": {"mimeType": mime, "data": data}} for mime, data in _base64_images(attachments)]


def _purge_stale_attachments(max_age_s: float = 86400.0) -> None:
    """Attachments are deleted with their session, but a killed process (e.g. the
    plugin-update restart) leaves them behind; drop anything older than a day."""
    cutoff = time.time() - max_age_s
    try:
        scratch = get_scratch_dir()
        # speech_*: the toolbar's clips (speech_player.py), deleted once played.
        for path in (*scratch.glob("paste_*"), *scratch.glob("speech_*.mp3")):
            try:
                if path.stat().st_mtime < cutoff:
                    path.unlink()
            except OSError:
                pass
    except OSError:
        pass


def _attachment_prompt(saved: list[tuple[Path, str, str]], text: str, tool: str = "view_file") -> str:
    if not saved:
        return text
    lines = "\n".join(
        f"- {path}（{ATTACHMENT_KIND_LABELS.get(kind, kind)}，原檔名：{name}）" for path, kind, name in saved
    )
    return (
        f"使用者附上了以下本機檔案，請先使用 {tool} 逐一讀取內容再回答：\n"
        f"{lines}\n\n{text}"
    )


def _token_count(usage: Any, *keys: str) -> int | None:
    """The sum of a CLI's token counts, None without any. Only a note under the reply: a
    count of another shape must not fail a turn that has its answer."""
    if not isinstance(usage, dict):
        return None
    return sum(v for v in map(usage.get, keys) if type(v) is int) or None


def _kill_quietly(proc: subprocess.Popen[str]) -> None:
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass


# Events of agy ("event") and Claude Code ("type") that only report progress.
PROGRESS_EVENTS = ("step_update", "stream_event", "assistant", "user", "rate_limit_event")

CLAUDE_API_IMAGE_TYPES = {"image/png", "image/jpeg", "image/gif", "image/webp"}


def _claude_api_user_content(text: str, attachments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Messages API content blocks for one user turn: images / PDFs as blocks,
    text files inlined, audio / video noted as unsupported."""
    blocks: list[dict[str, Any]] = []
    for att in attachments:
        parsed = _parse_data_url(str(att.get("dataUrl") or ""))
        if not parsed:
            continue
        mime, raw = parsed
        kind = _attachment_kind(att, mime)
        name = str(att.get("name") or "file")
        if kind == "image" and mime in CLAUDE_API_IMAGE_TYPES:
            blocks.append(
                {"type": "image", "source": {"type": "base64", "media_type": mime,
                                              "data": base64.standard_b64encode(raw).decode("ascii")}}
            )
        elif kind == "pdf":
            blocks.append(
                {"type": "document", "source": {"type": "base64", "media_type": "application/pdf",
                                                 "data": base64.standard_b64encode(raw).decode("ascii")},
                 "title": name}
            )
        elif kind == "text":
            body = raw.decode("utf-8", errors="replace")
            blocks.append({"type": "text", "text": f"[附件 {name}]\n```\n{body}\n```"})
        else:
            blocks.append({"type": "text", "text": f"[附件 {name}：此引擎無法讀取{ATTACHMENT_KIND_LABELS.get(kind, kind)}檔]"})
    blocks.append({"type": "text", "text": text.strip() or "（見附件）"})
    return blocks


def _pop_last_pair(history: list[Any]) -> bool:
    """Remove the newest user/assistant pair (any history shape). False if there is none."""
    if len(history) < 2:
        return False
    del history[-2:]
    return True


def _text_turns(turns: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """History records -> (user, assistant) text pairs, newest HISTORY_MAX_TURNS kept."""
    pairs: list[tuple[str, str]] = []
    for t in turns:
        user = str(t.get("user") or "").strip()
        names = [str(n) for n in (t.get("attachments") or []) if n]
        if names:
            user = f"（附件：{', '.join(names)}）\n{user}".strip()
        answer = str(t.get("assistant") or "").strip()
        if answer:
            pairs.append((user or "（附件）", answer))
    return pairs[-HISTORY_MAX_TURNS:]


def _codex_transcript(history: list[tuple[str, str]]) -> str:
    lines = []
    for role, body in history[-(HISTORY_MAX_TURNS * 2) :]:
        who = "User" if role == "user" else "Assistant"
        lines.append(f"{who}: {body}")
    return "\n\n".join(lines)



# Abort a busy turn after this many seconds without any output from the CLI.
STALL_TIMEOUT_S = 300
# A request for the user's approval that gets no answer is declined after this long.
APPROVAL_TIMEOUT_S = 300
# Finished turns whose tool calls are kept for the history record (newest last).
TOOL_RECORD_TURNS = 30
TOOL_RECORDS_PER_TURN = 60

# What the model is told when an action is not run (it then explains, see
# engines.computer_system_prompt; "interrupt": true would end the turn instead).
DECLINED_FOR_MODEL = (
    "The user declined this action, so it was not run. Do not try it another way: tell the user "
    "what you wanted to do and why, and let them decide."
)
EXPIRED_FOR_MODEL = (
    "The user did not answer within 5 minutes, so this action was not run. Do not retry it: tell "
    "the user what you wanted to do."
)
CANCELLED_FOR_MODEL = "The turn ended before the user answered, so this action was not run."
# Replayed API / Codex history: most recent turns kept, attachments only in the newest.
HISTORY_MAX_TURNS = 20
_BUSY_ERROR = "這個分頁仍在回覆中，請稍候或先點擊停止。"


def _trim_history(history: list[Any]) -> None:
    """Keep the last HISTORY_MAX_TURNS user/assistant pairs and drop base64 attachments
    from all but the latest pair, so each request stays small instead of re-sending
    every pasted screenshot forever."""
    excess = len(history) - HISTORY_MAX_TURNS * 2
    if excess > 0:
        del history[:excess]
    for turn in history[:-2]:
        if not isinstance(turn, dict):
            continue
        if isinstance(turn.get("parts"), list):  # Gemini
            turn["parts"] = [
                p if "inlineData" not in p else {"text": "[附件已省略]"} for p in turn["parts"]
            ]
        content = turn.get("content")
        if isinstance(content, list):  # Claude API
            turn["content"] = [
                b
                if not (isinstance(b, dict) and b.get("type") in ("image", "document"))
                else {"type": "text", "text": "[附件已省略]"}
                for b in content
            ]


@dataclass
class PendingApproval:
    """A tool call waiting for the user (an `interrupt` the page shows as a card)."""

    interrupt_id: str
    request_id: str
    tool_use_id: str
    tool_name: str
    tool_input: dict[str, Any]
    message_id: str
    remember: str
    created: float = field(default_factory=time.monotonic)


@dataclass
class PresetSession:
    preset_id: str
    model: str
    proc: subprocess.Popen[str]
    conversation_id: str | None = None
    first_turn_sent: bool = False
    busy: bool = False
    current_message_id: str | None = None
    turn_start_time: float = 0.0
    last_activity: float = field(default_factory=time.monotonic)
    temp_files: list[Path] = field(default_factory=list)
    stderr_lines: list[str] = field(default_factory=list)
    lock: threading.Lock = field(default_factory=threading.Lock)
    engine: str = ENGINE_AGY
    last_assistant_text: str = ""
    # The turn's error is the model's own text: never logged.
    private_error: bool = False
    # The user's text of the running turn, kept so a finished turn can join the transcript.
    current_user_text: str = ""
    # Exchanges on screen that this process was not asked for (AgyBridge.answer_known): told
    # to it before its next message.
    unseen: list[tuple[str, str]] = field(default_factory=list)
    # What the session was started with (Claude Code only; see engines.SessionCaps).
    caps: SessionCaps = NO_CAPS
    # Set once the session is refused (system/init reported more than it was started
    # with): nothing it prints afterwards is handled.
    refused: bool = False
    # True when a plain (NO_CAPS) Claude Code session was started with --restricted
    # (CLI >= 2.1.259) so _check_claude_init still validates its tools and mode.
    restricted_plain: bool = False
    # The running turn, as streamed: its text (tool calls split it into segments) and
    # its tool calls by id ({"name", "query"}; with computer access also kind, summary,
    # status and whether Flit approved it).
    turn_text: list[str] = field(default_factory=list)
    turn_tool_calls: dict[str, dict[str, Any]] = field(default_factory=dict)
    # A tool call came after text: the next text starts a new paragraph.
    pending_break: bool = False
    # Computer access: the Job Object holding the CLI and everything it starts, and the
    # tool calls waiting for the user by interrupt id. stdin_lock keeps a user message
    # and a permission answer (different threads) from interleaving on the pipe.
    job: Any = None
    # The work folder as resolved when the session started (caps.work_folder is the
    # setting, kept as is so a session is compared with the settings it came from).
    work_dir: str = ""
    approvals: dict[str, PendingApproval] = field(default_factory=dict)
    approvals_lock: threading.Lock = field(default_factory=threading.Lock)
    stdin_lock: threading.Lock = field(default_factory=threading.Lock)
    state_lock: threading.Lock = field(default_factory=threading.Lock)
    stderr_thread: threading.Thread | None = None

    def reset_turn(self) -> None:
        self.turn_text = []
        self.turn_tool_calls = {}
        self.pending_break = False


# Inline (selection action) sessions rotate: "__inline__" is a fresh, pre-initialised
# standby agy process; when an action runs it is promoted to "__inline_run__" and a new
# standby is spawned right away. Every action therefore starts on a clean conversation
# (agy re-sends ~2K extra context tokens per accumulated turn) without paying the ~3.6s
# process start-up, and the finished run is discarded.
INLINE_STANDBY = "__inline__"
INLINE_RUN = "__inline_run__"
# A word asks two things at the same time (FlitApp._look_up_word): its translation goes the
# usual way, the rest of its entry through this pair.
# `_transcript_engine` of a turn no engine was asked for (AgyBridge.answer_known).
ANSWER_KNOWN = "known"
INLINE_STANDBY_2 = "__inline_2__"
INLINE_RUN_2 = "__inline_run_2__"
# The translation of a word asked in the main window, beside the chat's own answer
# (FlitApp._translate_word_first). The toolbar's runs neither end it nor are ended by it.
INLINE_RUN_CHAT = "__inline_run_chat__"
# A cleared conversation can be put back for this long (undo_clear). The page offers it for
# UNDO_CLEAR_MS (useClearUndo.ts), which must be shorter. Kept in memory only, never on disk:
# with 保存對話 off the user wants nothing kept.
CLEARED_KEEP_S = 30.0
INLINE_SESSIONS = (INLINE_STANDBY, INLINE_RUN, INLINE_STANDBY_2, INLINE_RUN_2, INLINE_RUN_CHAT)
CHAT_RUN_PREFIX = "inline-chat-"  # its message ids
SECOND_IDLE_S = 180.0  # the second one waits only while words are being looked up


def _close_pipes(proc: Any, stderr_thread: threading.Thread | None = None) -> None:
    """Close a finished process's pipes from the thread that read its stdout. stderr is
    left to its own reader while that one is still reading: closing a pipe under a
    blocked read waits for it, and a program the CLI started can keep the pipe open."""
    names = ["stdin", "stdout"]
    if stderr_thread is None or not stderr_thread.is_alive() or stderr_thread is threading.current_thread():
        names.append("stderr")
    for name in names:
        pipe = getattr(proc, name, None)
        if pipe is not None:
            try:
                pipe.close()
            except Exception:
                pass


def _run_detached(fn: Callable[[], Any], name: str) -> None:
    """Run `fn` on a thread of its own, errors ignored (closing a network stream)."""

    def _run() -> None:
        try:
            fn()
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True, name=name).start()


def _one_line(text: str, limit: int = 300) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


class TurnLog:
    """Logs each chat turn's outcome and timing from the events sent to the page.
    Records engine, model, timings and reply length; never the prompt or reply text.
    Error messages are logged (one line, capped) when they are Flit's own text or the
    engine's stderr tail, which is what a failure report needs; an error made of the
    model's text, or from a session that searches or runs commands, by length only."""

    MAX_OPEN = 50

    def __init__(self) -> None:
        self._turns: dict[str, dict[str, Any]] = {}
        self._stopped: list[str] = []
        self._lock = threading.Lock()

    def start(self, message_id: str, preset_id: str, model: str, private: bool = False) -> None:
        """private: the turn's error text is logged by its length only (a session that
        searches or runs commands reports queries, commands and paths in it)."""
        if not message_id:
            return
        with self._lock:
            if len(self._turns) >= self.MAX_OPEN:
                self._turns.pop(next(iter(self._turns)))
            self._turns[message_id] = {
                "preset": preset_id, "model": model, "t0": time.perf_counter(), "first": None,
                "private": private,
                "searches": set(), "tools": set(), "blocked": set(),
                "asked": 0, "approved": 0, "denied": 0, "expired": 0,
            }

    def observe(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind not in ("delta", "done", "error", "activity", "tool_call", "interrupt", "interrupt_resolved"):
            return
        mid = str(event.get("messageId") or "")
        with self._lock:
            turn = self._turns.get(mid)
            if kind == "activity":
                # Counted only: the query itself never goes to the log.
                if turn is not None and event.get("activityType") == "SEARCH":
                    turn["searches"].add(str(event.get("activityId") or ""))
                return
            if kind in ("tool_call", "interrupt", "interrupt_resolved"):
                # Counted only: commands, paths and queries never go to the log.
                if turn is not None:
                    if kind == "tool_call":
                        call_id = str(event.get("toolCallId") or "")
                        turn["tools"].add(call_id)
                        if event.get("status") == "blocked":
                            turn["blocked"].add(call_id)
                    elif kind == "interrupt":
                        turn["asked"] += 1
                    elif event.get("outcome") in ("approved", "denied", "expired"):
                        turn[str(event["outcome"])] += 1
                return
            if kind == "delta":
                if turn is not None and turn["first"] is None:
                    turn["first"] = time.perf_counter() - turn["t0"]
                return
            self._turns.pop(mid, None)
            if turn is None and mid in self._stopped:
                self._stopped.remove(mid)
                return
        model = turn["model"] if turn else "?"
        took = f"{time.perf_counter() - turn['t0']:.2f}s" if turn else "?"
        first = f"{turn['first']:.2f}s" if turn and turn["first"] is not None else "-"
        searches = f" searches={len(turn['searches'])}" if turn and turn["searches"] else ""
        if turn and turn["tools"]:
            searches += (
                f" tools={len(turn['tools'])} asked={turn['asked']} approved={turn['approved']}"
                f" denied={turn['denied']} blocked={len(turn['blocked'])}"
                + (f" expired={turn['expired']}" if turn["expired"] else "")
            )
        if kind == "done":
            log.info(
                "chat turn ok [%s]: first_token=%s done=%s chars=%d%s%s",
                model, first, took, len(str(event.get("text") or "")), searches,
                f" incomplete={event['incomplete']}" if event.get("incomplete") else "",
            )
        else:
            error = str(event.get("error") or "")
            log.warning(
                "chat turn failed [%s] after %s%s: %s",
                model, took, searches,
                f"({len(error)} chars, not logged)" if turn and turn.get("private") else _one_line(error),
            )

    def make_private(self, message_id: str | None) -> None:
        """The turn's error is the model's own text: log its length only."""
        with self._lock:
            turn = self._turns.get(str(message_id or ""))
            if turn is not None:
                turn["private"] = True

    def stopped(self, preset_id: str) -> None:
        with self._lock:
            mids = [m for m, t in self._turns.items() if t["preset"] == preset_id]
            turns = [self._turns.pop(m) for m in mids]
            # The killed process may still report an error for this turn: not a failure.
            self._stopped.extend(mids)
            del self._stopped[: -self.MAX_OPEN]
        for turn in turns:
            log.info("chat turn stopped by user [%s] after %.2fs", turn["model"], time.perf_counter() - turn["t0"])


@dataclass
class ClearedConversation:
    """What the engines knew of a conversation that was just cleared (AgyBridge.undo_clear)."""

    preset_id: str
    undo_id: str
    at: float
    transcript: list[tuple[str, str]] | None
    transcript_engine: str | None
    last_engine: str | None
    gemini: list[dict[str, Any]] | None
    claude: list[dict[str, Any]] | None
    codex: list[tuple[str, str]] | None


class AgyBridge:
    def __init__(
        self,
        emit_event: Callable[[dict[str, Any]], None],
        idle_reclaim_minutes: int = 30,
        auto_clean: bool = True,
    ) -> None:
        self._turn_log = TurnLog()

        def _emit_and_log(event: dict[str, Any]) -> None:
            emit_event(event)
            try:
                self._turn_log.observe(event)
            except Exception:
                log.debug("turn log failed", exc_info=True)

        self._emit = _emit_and_log
        self._idle_reclaim_minutes = max(0, int(idle_reclaim_minutes))
        self._auto_clean = auto_clean
        self._sessions: dict[str, PresetSession] = {}
        self._api_histories: dict[str, list[dict[str, Any]]] = {}
        self._api_cancel: dict[str, threading.Event] = {}
        self._api_busy: dict[str, threading.Event] = {}
        self._api_closers: dict[str, Callable[[], None]] = {}
        self._dispatch_counts: dict[str, int] = {}
        self._claude_histories: dict[str, list[dict[str, Any]]] = {}
        self._anthropic_api_key = ""
        self._anthropic_clients: dict[str, Any] = {}
        self._anthropic_client_lock = threading.Lock()
        self._codex_histories: dict[str, list[tuple[str, str]]] = {}
        self._codex_procs: dict[str, subprocess.Popen[str]] = {}
        # agy / Claude Code turns as plain text, replayed into the first message of a new
        # process (after stop, idle reclaim, a model change or a restored conversation) so
        # the engine's context always matches the conversation on screen.
        self._transcripts: dict[str, list[tuple[str, str]]] = {}
        # Engine of each preset's latest chat turn: decides which history drop_last_turn edits.
        self._last_engine: dict[str, str] = {}
        # Engine that answered the newest turn in _transcripts (absent after a restore:
        # every history then holds the same turns). An API / Codex engine whose own
        # history is older than that is rebuilt from the transcript before its next turn.
        self._transcript_engine: dict[str, str] = {}
        # Counts stop / clear / restore per preset. A turn still on its way to a process
        # (waiting for it to start) compares the count it was sent at: the process now
        # starts outside self._lock, so stop_generation finds no session to end then.
        self._stop_marks: dict[str, int] = {}
        # The conversation cleared last, for undo_clear (one at a time).
        self._cleared: ClearedConversation | None = None
        # Computer access: what the user allowed for the rest of a conversation
        # (tool_policy.remember_key values; memory only, cleared with the conversation),
        # kept with the powers and folder they were given for: a session started with
        # other caps or in another folder never sees them (see _granted). And the tool
        # calls of recently finished turns by message id, for the history record.
        self._grants: dict[str, tuple[tuple[Any, ...], set[str]]] = {}
        self._finished_tools: dict[str, list[dict[str, str]]] = {}
        self._inline_callbacks: dict[str, Callable[[str, str | None], None]] = {}
        self._inline_delta_callbacks: dict[str, Callable[[str], None]] = {}
        self._inline_gen = 0
        self._preset_locks: dict[str, threading.Lock] = {}
        self._history_lock = threading.Lock()
        self._lock = threading.Lock()
        # monotonic time of the most recent agy.exe spawn; used by the hide-on-blur
        # guard to ignore console-host focus flashes during CLI start-up.
        self._last_spawn_at = 0.0
        self._stop_reaper = threading.Event()
        threading.Thread(target=self._reaper_loop, daemon=True, name="FlitReaper").start()
        threading.Thread(target=_purge_stale_attachments, daemon=True, name="ScratchPurge").start()

    def _preset_lock(self, preset_id: str) -> threading.Lock:
        with self._lock:
            lock = self._preset_locks.get(preset_id)
            if lock is None:
                lock = self._preset_locks[preset_id] = threading.Lock()
            return lock

    def has_active_streams(self) -> bool:
        # Without the lock: the UI thread asks (hide on blur). Each read is atomic under
        # the GIL and list() copies the dict in one step; a read a moment stale is fine.
        if self._api_busy or self._dispatch_counts:
            return True
        return any(sess.busy for sess in list(self._sessions.values()))

    def has_recent_spawn(self, within_seconds: float = 12.0) -> bool:
        """True if an agy.exe process was started within the last `within_seconds`."""
        last = self._last_spawn_at
        return bool(last) and (time.monotonic() - last) <= within_seconds

    def get_child_pids(self) -> set[int]:
        with self._lock:
            pids = {
                sess.proc.pid
                for sess in self._sessions.values()
                if sess.proc.poll() is None and sess.proc.pid
            }
            pids |= {p.pid for p in self._codex_procs.values() if p.poll() is None and p.pid}
            return pids

    def configure(self, idle_reclaim_minutes: int, auto_clean: bool, anthropic_api_key: str | None = None) -> None:
        self._idle_reclaim_minutes = max(0, int(idle_reclaim_minutes))
        self._auto_clean = auto_clean
        if anthropic_api_key is not None:
            self._anthropic_api_key = str(anthropic_api_key or "")

    def _reaper_loop(self) -> None:
        last_scratch_purge = time.monotonic()  # __init__ already purged once
        while not self._stop_reaper.wait(timeout=15.0):
            now = time.monotonic()
            if now - last_scratch_purge > 6 * 3600:
                # A Flit that stays up for days never hits the startup purge again.
                last_scratch_purge = now
                _purge_stale_attachments()
            self._reap_once(now)

    def _reap_once(self, now: float) -> None:
        """One pass of the reaper: expire unanswered approvals, abort stalled turns and
        end sessions idle past the reclaim time."""
        minutes = self._idle_reclaim_minutes
        cutoff = now - (minutes * 60.0) if minutes > 0 else float("-inf")
        to_reap: list[PresetSession] = []
        stalled: list[PresetSession] = []
        waiting: list[PresetSession] = []
        with self._lock:
            if self._cleared is not None and now - self._cleared.at > CLEARED_KEEP_S:
                self._cleared = None
            for pid, sess in list(self._sessions.items()):
                if sess.busy:
                    if sess.approvals:
                        # Waiting for the user is not a stall; the request itself
                        # expires below.
                        waiting.append(sess)
                        continue
                    # A turn with no output at all for this long is a hung CLI:
                    # without this it stays busy forever and blocks hide-on-blur.
                    if now - sess.last_activity > STALL_TIMEOUT_S:
                        stalled.append(self._sessions.pop(pid))
                    continue
                if pid == INLINE_STANDBY:
                    # The single standby inline process is the selection-action fast
                    # path; reclaiming it would bring back the ~3.6s cold start.
                    continue
                if sess.last_activity < (now - SECOND_IDLE_S if pid == INLINE_STANDBY_2 else cutoff):
                    to_reap.append(self._sessions.pop(pid))
        for sess in waiting:
            self._expire_approvals(sess, now)
        for sess in stalled:
            log.warning("turn stalled for %ss, aborting (%s)", STALL_TIMEOUT_S, sess.preset_id)
            self._turn_finished(sess, False, "", "回覆逾時（超過 5 分鐘沒有任何進度），已中止。請再試一次。")
            self._terminate_session(sess, auto_clean=self._auto_clean)
        for sess in to_reap:
            self._terminate_session(sess, auto_clean=self._auto_clean)
            self._emit(
                {
                    "type": "status",
                    "presetId": sess.preset_id,
                    "statusText": "idle",
                }
            )

    def _resolve_caps(self, model: str, caps: SessionCaps) -> SessionCaps:
        """The caps a session for `model` really gets: only Claude Code takes any, and
        each only from a CLI new enough for it. The first check may run
        `claude --version`, so call this outside self._lock. The work folder is checked
        when the session starts (_start_session), so a bad one fails the turn with its
        reason instead of quietly running without computer access."""
        if caps == NO_CAPS or split_engine(model)[0] != ENGINE_CLAUDE_CODE:
            return NO_CAPS
        exe = find_claude_executable()
        if caps.web_search and not claude_code_supports_web_search(exe):
            caps = replace(caps, web_search=False)
        if caps.computer and not claude_code_supports_computer(exe):
            caps = replace(caps, computer=False, work_folder="")
        if not caps.computer and caps.work_folder:
            caps = replace(caps, work_folder="")
        if caps.computer:
            # The folder check and deny rules run in _start_session under self._lock;
            # resolving the protected folders they need (~20-40 ms) happens here.
            tool_policy.warm_cache()
        return caps

    def _start_session(self, preset_id: str, model: str, caps: SessionCaps = NO_CAPS) -> PresetSession:
        engine, raw_model = split_engine(model)
        if engine != ENGINE_CLAUDE_CODE or preset_id in INLINE_SESSIONS:
            # Selection-toolbar runs never get capabilities.
            caps = NO_CAPS
        cwd = str(get_scratch_dir())
        work_dir = ""
        if caps.computer:
            # Checked again at every start: the folder may have been moved, deleted or
            # turned into a link since it was picked.
            work_dir, reason = tool_policy.validate_work_folder(caps.work_folder)
            if not work_dir:
                raise RuntimeError(f"操作電腦無法開始：{reason}。請到「設定 → 對話分頁」重新選擇工作資料夾。")
            cwd = work_dir
        restricted_plain = False
        if engine == ENGINE_CLAUDE_CODE:
            exe = find_claude_executable()
            if not exe:
                raise RuntimeError("找不到 Claude Code（claude）。請先安裝：npm i -g @anthropic-ai/claude-code")
            alias, effort = split_effort(raw_model or "sonnet")
            run_caps = replace(caps, work_folder=work_dir) if caps.computer else caps
            restricted_plain = run_caps == NO_CAPS and claude_code_supports_web_search(exe)
            cmd = claude_code_command(
                exe, alias or "sonnet", effort, run_caps, restrict_plain=restricted_plain
            )
        elif engine == ENGINE_AGY:
            agy = find_agy_executable()
            if not agy:
                raise RuntimeError(
                    "找不到 Antigravity CLI（agy）。請在上方模型選單改用 Claude Code、Codex 或 API 模型，"
                    "或安裝 agy 後重新開啟 Flit。"
                )

            cmd = [
                agy,
                "--input-format",
                "stream-json",
                "--output-format",
                "stream-json",
                "--disable-slash-commands",
                # Plan mode denies shell commands and file edits but keeps view_file
                # (attachments) and plain answers. Selected text from web pages reaches
                # this agent verbatim, so without it a prompt injection could run
                # commands on the user's machine (verified: default mode runs them,
                # --sandbox and a permissions deny list do not stop it).
                "--mode",
                "plan",
            ]
            if raw_model:
                if raw_model.startswith("-") or re.search(r"[\x00-\x1f&|><%;`^\"']", raw_model):
                    raise ValueError(f"不支援的模型名稱：{raw_model!r}")
                cmd.extend(["--model", raw_model])
                if raw_model.endswith("-low"):
                    cmd.extend(["--effort", "low"])
            suppress_agy_auto_update()
        else:
            raise RuntimeError(f"引擎 {engine} 不使用常駐程序")

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"
        if caps.web_search:
            # Counted per turn by the CLI; a search past it returns "not performed".
            env["CLAUDE_CODE_MAX_WEB_SEARCHES_PER_SESSION"] = str(MAX_WEB_SEARCHES_PER_TURN)
        if caps.computer:
            # Commands do not see secret-looking environment variables (API keys,
            # tokens), and cannot keep running in the background after a turn.
            env["CLAUDE_CODE_SUBPROCESS_ENV_SCRUB"] = "1"
            env["CLAUDE_CODE_DISABLE_BACKGROUND_TASKS"] = "1"

        popen_args: dict[str, Any] = dict(
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=cwd,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            startupinfo=_hidden_startupinfo(),
        )
        self._last_spawn_at = time.monotonic()
        job = None
        if caps.computer:
            # Everything the session starts lives in one Job Object: stop, clear, idle
            # reclaim or Flit exiting end the whole tree, and it cannot use the clipboard.
            # No job, no session: running commands without it is not an option.
            try:
                job = job_guard.SessionJob()
                proc = job_guard.popen_in_job(cmd, job, creationflags=CREATE_NO_WINDOW, **popen_args)
            except OSError as exc:
                if job is not None:
                    job.close()
                log.warning("computer access session not started: job object failed (%s)", exc.__class__.__name__)
                raise RuntimeError("無法建立程序管制（Windows Job Object），為了安全沒有啟動操作電腦。") from exc
        else:
            proc = subprocess.Popen(cmd, creationflags=CREATE_NO_WINDOW, **popen_args)

        session = PresetSession(
            preset_id=preset_id,
            model=model,
            proc=proc,
            engine=engine,
            caps=caps,
            job=job,
            work_dir=work_dir,
            restricted_plain=restricted_plain,
        )
        # "Allow for this conversation" holds for the powers and folder it was given in:
        # a session started with others, also after a stop, an idle reclaim or a crash left
        # no live session to compare with, drops it.
        with self._lock:
            entry = self._grants.get(preset_id)
            if entry is not None and entry[0] != self._grant_scope(session):
                del self._grants[preset_id]
        stderr_thread = threading.Thread(
            target=self._read_stderr,
            args=(session,),
            daemon=True,
            name=f"AgyStderr-{preset_id}",
        )
        session.stderr_thread = stderr_thread
        stderr_thread.start()
        threading.Thread(
            target=self._read_stdout,
            args=(session,),
            daemon=True,
            name=f"AgyStdout-{preset_id}",
        ).start()
        return session

    def _read_stderr(self, session: PresetSession) -> None:
        if not session.proc.stderr:
            return
        try:
            for line in session.proc.stderr:
                cleaned = line.strip()
                if cleaned:
                    session.stderr_lines.append(cleaned)
                    if len(session.stderr_lines) > 30:
                        session.stderr_lines.pop(0)
        except Exception:
            pass

    def _turn_delta(self, session: PresetSession, delta: str) -> None:
        session.last_activity = time.monotonic()
        dcb = self._inline_delta_callbacks.get(session.current_message_id or "")
        if dcb is not None:
            try:
                dcb(delta)
            except Exception:
                pass
            return
        if session.preset_id in INLINE_SESSIONS:
            return
        self._emit(
            {
                "type": "delta",
                "presetId": session.preset_id,
                "messageId": session.current_message_id,
                "text": delta,
            }
        )

    def _turn_finished(
        self,
        session: PresetSession,
        ok: bool,
        text: str,
        err: str,
        total_tokens: Any = None,
        fallback_elapsed: Any = None,
    ) -> None:
        with session.state_lock:
            msg_id = session.current_message_id
            if not session.busy and not msg_id:
                return
            session.last_activity = time.monotonic()
            elapsed = (
                round(time.perf_counter() - session.turn_start_time, 2)
                if session.turn_start_time > 0
                else fallback_elapsed
            )
            session.busy = False
            session.current_message_id = None
            session.turn_start_time = 0.0
            user_text, session.current_user_text = session.current_user_text, ""
            # The turn's calls, taken before reset_turn() starts an empty map: a request
            # still open is cancelled in these (looked up in the new map it was not
            # found, and its record stayed "asking").
            turn_calls = session.turn_tool_calls
            session.reset_turn()

        if session.caps.computer:
            # A request still waiting is moot once its turn is over.
            for pending in self._take_approvals(session):
                self._settle(session, pending, "cancelled", calls=turn_calls)
            self._keep_tool_records(msg_id, turn_calls)

        with self._lock:
            self._inline_delta_callbacks.pop(msg_id or "", None)
            cb = self._inline_callbacks.pop(msg_id or "", None)
        if cb is not None:
            try:
                cb(text if ok else "", None if ok else err)
            except Exception:
                pass
            return
        if session.preset_id in INLINE_SESSIONS:
            return
        if ok:
            if text.strip():
                with self._lock:
                    transcript = self._transcripts.setdefault(session.preset_id, [])
                    transcript.append(("user", user_text or "（附件）"))
                    transcript.append(("assistant", text))
                    _trim_history(transcript)
                    self._transcript_engine[session.preset_id] = session.engine
            self._emit(
                {
                    "type": "done",
                    "presetId": session.preset_id,
                    "messageId": msg_id,
                    "text": text,
                    "durationSeconds": elapsed,
                    "totalTokens": total_tokens,
                }
            )
        else:
            self._emit(
                {
                    "type": "error",
                    "presetId": session.preset_id,
                    "messageId": msg_id,
                    "error": err,
                }
            )

    def _handle_agy_event(self, session: PresetSession, event: dict[str, Any]) -> None:
        ev_type = event.get("event")
        if ev_type == "init":
            cid = event.get("conversation_id")
            if cid:
                session.conversation_id = cid
        elif ev_type == "step_update":
            su = event.get("step_update") or {}
            cid = su.get("conversation_id")
            if cid:
                session.conversation_id = cid
            if su.get("step_type") == "agent_response":
                delta = su.get("text_delta")
                if delta:
                    self._turn_delta(session, delta)
        elif ev_type == "result":
            res = event.get("result") or {}
            cid = res.get("conversation_id")
            if cid:
                session.conversation_id = cid
            if not session.busy:
                return
            status = res.get("status")
            if status == "SUCCESS":
                self._turn_finished(
                    session, True, str(res.get("response") or ""), "",
                    _token_count(res.get("usage"), "total_tokens"), res.get("duration_seconds"),
                )
            else:
                err_msg = str(res.get("error") or "") or f"執行未成功（狀態：{status}）"
                self._turn_finished(session, False, "", err_msg)

    def _claude_text(self, session: PresetSession, text: str) -> None:
        if session.pending_break:
            # Text after a tool call is a new paragraph, not a continuation of the
            # sentence before the call.
            session.pending_break = False
            text = "\n\n" + text
        session.turn_text.append(text)
        self._turn_delta(session, text)

    def _emit_activity(self, session: PresetSession, activity_id: str, content: dict[str, Any]) -> None:
        """A search step of the running turn, shaped like AG-UI's ActivitySnapshot (each
        event replaces the previous state of the same activity)."""
        if session.preset_id in INLINE_SESSIONS or not session.current_message_id:
            return
        self._emit(
            {
                "type": "activity",
                "presetId": session.preset_id,
                "messageId": session.current_message_id,
                "activityType": "SEARCH",
                "activityId": activity_id,
                "content": content,
            }
        )

    def _claude_tool_call(self, session: PresetSession, block: dict[str, Any]) -> None:
        """A tool call, seen first as its stream block starts (no input yet) and again
        as a whole once its input is complete."""
        tool_id = str(block.get("id") or "")
        if not tool_id:
            return
        name = str(block.get("name") or "")
        if session.caps.computer:
            tool_input = block.get("input")
            fresh = tool_id not in session.turn_tool_calls
            call = self._computer_call(session, tool_id, name, tool_input if isinstance(tool_input, dict) else {})
            if fresh or call.pop("described", False):
                self._emit_tool_call(session, tool_id, call)
            return
        call = session.turn_tool_calls.get(tool_id)
        if call is None:
            call = session.turn_tool_calls[tool_id] = {"name": name, "query": ""}
            if session.turn_text:
                session.pending_break = True
        if name != "WebSearch":
            return
        tool_input = block.get("input")
        query = str(tool_input.get("query") or "") if isinstance(tool_input, dict) else ""
        if query:
            call["query"] = _one_line(query, 200)
        self._emit_activity(session, tool_id, {"status": "searching", "query": call["query"]})

    def _claude_tool_results(self, session: PresetSession, event: dict[str, Any]) -> None:
        blocks = [
            b for b in ((event.get("message") or {}).get("content") or [])
            if isinstance(b, dict) and b.get("type") == "tool_result"
        ]
        for block in blocks:
            tool_id = str(block.get("tool_use_id") or "")
            call = session.turn_tool_calls.get(tool_id)
            if session.caps.computer:
                if call is not None and not self._computer_tool_result(session, tool_id, call, block):
                    return  # the session was ended
                continue
            if call is None or call["name"] != "WebSearch":
                continue
            content: dict[str, Any] = {"status": "done", "query": call["query"]}
            if block.get("is_error"):
                content["status"] = "failed"
            elif len(blocks) == 1:
                # tool_use_result describes the event's only result (with several it
                # would be unclear which one, and the count is left out).
                count = web_search_outcome(event.get("tool_use_result"))
                if count is None:
                    content["status"] = "failed"
                else:
                    content["resultCount"] = count
                    # The page lists them under the step (never logged).
                    links = web_search_links(event.get("tool_use_result"))
                    if links:
                        content["results"] = links
            self._emit_activity(session, tool_id, content)

    def _check_claude_init(self, session: PresetSession, event: dict[str, Any]) -> None:
        """A session with capabilities (or a --restricted plain session) must report
        exactly what it was started with: no tool beyond its list; for web search /
        restricted plain the dontAsk permission mode; with computer access the default
        mode (every change asks), the work folder as its directory and no MCP server.
        Anything else (a CLI that ignores a flag, say) ends the session before it acts."""
        if (session.caps == NO_CAPS and not session.restricted_plain) or session.refused:
            return
        caps = session.caps
        expected = set(claude_code_tools(caps))
        tools = event.get("tools")
        reported = {str(t) for t in tools} if isinstance(tools, list) else None
        mode = str(event.get("permissionMode") or "")
        if caps.computer:
            cwd = str(event.get("cwd") or "")
            servers = event.get("mcp_servers")
            mode_ok = mode == "default"
            place_ok = bool(cwd) and tool_policy.same_path(cwd, session.work_dir) and not servers
        else:
            mode_ok = (not caps.web_search and not session.restricted_plain) or mode == "dontAsk"
            place_ok = True
        if reported is not None and reported <= expected and mode_ok and place_ok:
            return
        extra = sorted(reported - expected) if reported is not None else ["(no tool list)"]
        log.warning(
            "claude code session refused: unexpected tools %s, permission mode %s or folder/MCP (%s)",
            ",".join(extra) or "-", mode or "?", session.preset_id,
        )
        session.refused = True
        # Remove from _sessions BEFORE _turn_finished re-enables sending so an immediate
        # retry cannot reuse this refused session while _terminate_session is closing it.
        with self._lock:
            if self._sessions.get(session.preset_id) is session:
                self._sessions.pop(session.preset_id, None)
        self._forget_grants(session)
        if session.busy and session.current_message_id:
            self._turn_finished(
                session, False, "",
                "Claude Code 回報的工具或權限和 Flit 啟動它時指定的不同，為了安全已停止這次回覆。"
                "請更新 Flit，或先關閉這個分頁的網路搜尋與操作電腦。",
            )
        self._terminate_session(session, auto_clean=self._auto_clean)

    # ------------------------------------------------------------------ #
    # Computer access: tool calls, approvals (Claude Code only)
    # ------------------------------------------------------------------ #

    def _computer_call(
        self, session: PresetSession, tool_id: str, name: str, tool_input: dict[str, Any]
    ) -> dict[str, Any]:
        """The record of one tool call of the running turn, created on first sight (a
        stream block start, the complete assistant message or a permission request,
        whichever comes first) and described once its input is known."""
        call = session.turn_tool_calls.get(tool_id)
        if call is None:
            call = session.turn_tool_calls[tool_id] = {
                "name": name, "query": "", "kind": tool_policy.tool_kind(name), "summary": "",
                "status": "running", "approved": False, "labels": [], "block": "",
                "messageId": session.current_message_id or "",
            }
            if session.turn_text:
                session.pending_break = True
        if tool_input and not call["summary"]:
            call["summary"] = tool_policy.summary(name, tool_input, session.work_dir)
            if name == "WebSearch":
                call["query"] = call["summary"]
            # Evaluate every tool (including Read / Glob / Grep or unexpected tools) so an
            # unasked-for blocked action is caught in _computer_tool_result.
            call["policyBlocked"] = tool_policy.evaluate(
                name, tool_input, session.work_dir, "", claude_code_tools(session.caps)
            ).blocked
            call["described"] = True
        return call

    def _emit_tool_call(self, session: PresetSession, tool_id: str, call: dict[str, Any]) -> None:
        """One tool call's state, shaped like AG-UI's ToolCallStart/ToolCallResult but
        sent as snapshots: each event replaces the previous state of the same call."""
        call.pop("described", None)
        message_id = call.get("messageId") or session.current_message_id
        if not message_id or session.preset_id in INLINE_SESSIONS:
            return
        self._emit(
            {
                "type": "tool_call",
                "presetId": session.preset_id,
                "messageId": message_id,
                "toolCallId": tool_id,
                "toolCallName": call["name"],
                "kind": call["kind"],
                "summary": call["summary"],
                "status": call["status"],
                "labels": list(call.get("labels") or []),
                "block": call.get("block") or "",
                "remembered": bool(call.get("remembered")),
            }
        )

    def _computer_tool_result(
        self, session: PresetSession, tool_id: str, call: dict[str, Any], block: dict[str, Any]
    ) -> bool:
        """Record a tool call's result. A change, a search or a command Flit would block
        that ran although Flit never allowed it means the CLI did not ask as it was
        started to: the session ends at once (returns False)."""
        failed = bool(block.get("is_error"))
        needs_flit = call["name"] in ("Write", "Edit", "WebSearch") or bool(call.get("policyBlocked"))
        if not failed and needs_flit and not call.get("approved"):
            log.warning(
                "claude code ran %s without Flit's approval; session ended (%s)", call["name"], session.preset_id
            )
            session.refused = True
            with self._lock:
                if self._sessions.get(session.preset_id) is session:
                    self._sessions.pop(session.preset_id, None)
            self._forget_grants(session)
            call["status"] = "blocked"
            call["block"] = "unapproved"
            self._emit_tool_call(session, tool_id, call)
            if session.busy and session.current_message_id:
                self._turn_finished(
                    session, False, "",
                    "Claude Code 執行了沒有經過你允許的動作，為了安全已結束這個工作階段並停止它啟動的所有程式。"
                    "請檢查工作資料夾，並更新 Flit 或 Claude Code。",
                )
            self._terminate_session(session, auto_clean=self._auto_clean)
            return False
        emit_update = False
        with session.approvals_lock:
            if call["status"] in ("running", "asking"):
                call["status"] = "failed" if failed else "done"
                emit_update = True
        if emit_update:
            self._emit_tool_call(session, tool_id, call)
        return True

    def _claude_permission_denied(self, session: PresetSession, event: dict[str, Any]) -> None:
        """The CLI refused a call by itself (outside the folder, a deny rule)."""
        if not session.caps.computer:
            return
        tool_id = str(event.get("tool_use_id") or "")
        if not tool_id:
            return
        call = self._computer_call(session, tool_id, str(event.get("tool_name") or ""), {})
        call["status"] = "blocked"
        call["block"] = "cli"
        self._emit_tool_call(session, tool_id, call)

    def _write_control(self, session: PresetSession, response: dict[str, Any]) -> None:
        line = json.dumps({"type": "control_response", "response": response}, ensure_ascii=False)
        with session.stdin_lock:
            try:
                stdin = session.proc.stdin
                if stdin and not stdin.closed:
                    stdin.write(line + "\n")
                    stdin.flush()
            except (OSError, ValueError):
                log.debug("permission answer not delivered (%s)", session.preset_id)

    def _answer_permission(
        self, session: PresetSession, request_id: str, allow: bool, message: str = "",
        tool_input: dict[str, Any] | None = None,
    ) -> None:
        # An allow repeats the input exactly as evaluated and shown, so what runs is
        # what the user saw; Flit never changes it or takes the CLI's suggested rules.
        response = (
            {"behavior": "allow", "updatedInput": tool_input or {}}
            if allow else {"behavior": "deny", "message": message or DECLINED_FOR_MODEL}
        )
        self._write_control(session, {"subtype": "success", "request_id": request_id, "response": response})

    def _claude_control_request(self, session: PresetSession, event: dict[str, Any]) -> None:
        request_id = event.get("request_id")
        request = event.get("request")
        if not isinstance(request_id, str) or not request_id or len(request_id) > 200:
            return  # nothing to answer to
        if not isinstance(request, dict) or request.get("subtype") != "can_use_tool":
            self._write_control(
                session, {"subtype": "error", "request_id": request_id, "error": "Not supported by Flit."}
            )
            return
        caps = session.caps
        tool_name = str(request.get("tool_name") or "")
        raw_input = request.get("input")
        tool_input: dict[str, Any] = raw_input if isinstance(raw_input, dict) else {}
        tool_id = str(request.get("tool_use_id") or "") or f"req-{request_id[:40]}"
        if not caps.computer or not session.busy or not session.current_message_id:
            self._answer_permission(session, request_id, False, "Not available in this session.")
            return
        blocked_path = request.get("blocked_path")
        verdict = tool_policy.evaluate(
            tool_name, tool_input, session.work_dir,
            blocked_path if isinstance(blocked_path, str) else "", claude_code_tools(caps),
        )
        call = self._computer_call(session, tool_id, tool_name, tool_input)
        call["labels"] = list(verdict.labels)
        if verdict.blocked:
            call["status"] = "blocked"
            call["block"] = verdict.category
            reason = tool_policy.BLOCK_REASONS_FOR_MODEL.get(verdict.category, "Flit does not allow it")
            self._answer_permission(
                session, request_id, False,
                f"Flit blocked this action because {reason}. It was not run, and no Flit setting "
                "allows it. Do not try it another way: tell the user what you wanted to do and why.",
            )
            self._emit_tool_call(session, tool_id, call)
            return
        remember = tool_policy.remember_key(tool_name, tool_input, verdict)
        if self._granted(session, remember):
            call.update(status="running", approved=True, remembered=True)
            if tool_name in tool_policy.FILE_WRITE_TOOLS:
                self._forget_commands(session)
            self._answer_permission(session, request_id, True, tool_input=tool_input)
            self._emit_tool_call(session, tool_id, call)
            return
        pending = PendingApproval(
            interrupt_id=secrets.token_urlsafe(12), request_id=request_id, tool_use_id=tool_id,
            tool_name=tool_name, tool_input=tool_input, message_id=session.current_message_id,
            remember=remember,
        )
        with session.approvals_lock:
            session.approvals[pending.interrupt_id] = pending
        call["status"] = "asking"
        self._emit_tool_call(session, tool_id, call)
        # Shaped like AG-UI's interrupt: the run waits here until the page resolves it.
        self._emit(
            {
                "type": "interrupt",
                "presetId": session.preset_id,
                "messageId": pending.message_id,
                "interruptId": pending.interrupt_id,
                "reason": "tool_call",
                "toolCallId": tool_id,
                "toolCallName": tool_name,
                "card": tool_policy.describe(tool_name, tool_input, session.work_dir),
                "labels": list(verdict.labels),
                "remember": remember.split(":", 1)[0] if remember else "",
                "expiresAt": int((time.time() + APPROVAL_TIMEOUT_S) * 1000),
            }
        )

    @staticmethod
    def _grant_scope(session: PresetSession) -> tuple[Any, ...]:
        return (session.caps, session.work_dir)

    def _granted(self, session: PresetSession, key: str) -> bool:
        if not key:
            return False
        with self._lock:
            entry = self._grants.get(session.preset_id)
            return entry is not None and entry[0] == self._grant_scope(session) and key in entry[1]

    def _grant(self, session: PresetSession, key: str) -> None:
        scope = self._grant_scope(session)
        with self._lock:
            entry = self._grants.get(session.preset_id)
            if entry is None or entry[0] != scope:
                entry = self._grants[session.preset_id] = (scope, set())
            entry[1].add(key)

    def _forget_commands(self, session: PresetSession) -> None:
        """A file was changed: a remembered command may now run other code (a test
        suite's conftest.py, package.json scripts, a build script it calls), so each
        remembered command asks again."""
        with self._lock:
            entry = self._grants.get(session.preset_id)
            if entry is not None:
                entry[1].difference_update([k for k in entry[1] if k.startswith("command:")])

    def _forget_grants(self, session: PresetSession) -> None:
        with self._lock:
            self._grants.pop(session.preset_id, None)

    def _claude_control_cancel(self, session: PresetSession, event: dict[str, Any]) -> None:
        """The CLI no longer needs an answer (its turn was interrupted)."""
        request_id = event.get("request_id")
        with session.approvals_lock:
            gone = [p for p in session.approvals.values() if p.request_id == request_id]
            for p in gone:
                session.approvals.pop(p.interrupt_id, None)
        for p in gone:
            self._settle(session, p, "cancelled", answer=False)

    def _take_approvals(self, session: PresetSession) -> list[PendingApproval]:
        with session.approvals_lock:
            pending = list(session.approvals.values())
            session.approvals.clear()
        return pending

    def _settle(
        self, session: PresetSession, pending: PendingApproval, outcome: str,
        remember: bool = False, answer: bool = True,
        calls: dict[str, dict[str, Any]] | None = None,
    ) -> None:
        """Answer the CLI for a request taken out of session.approvals, and tell the page.
        outcome: approved, denied, expired or cancelled. `calls`: the tool calls of a
        turn that has already ended (the session's map is the next turn's by then)."""
        call = (session.turn_tool_calls if calls is None else calls).get(pending.tool_use_id)
        next_status = {"approved": "running", "denied": "denied", "expired": "expired"}.get(outcome, "cancelled")
        should_emit_call = False
        # Transition call state BEFORE writing to CLI stdin so a fast tool_result on
        # stdout can never see stale "asking" (or beat us and get overwritten back to "running").
        with session.approvals_lock:
            if call is not None:
                if answer and outcome == "approved":
                    call["approved"] = True
                if call["status"] == "asking":
                    call["status"] = next_status
                    should_emit_call = True
        if answer:
            if outcome == "approved":
                if pending.tool_name in tool_policy.FILE_WRITE_TOOLS:
                    self._forget_commands(session)
                if remember and pending.remember:
                    self._grant(session, pending.remember)
                self._answer_permission(session, pending.request_id, True, tool_input=pending.tool_input)
            else:
                message = {"denied": DECLINED_FOR_MODEL, "expired": EXPIRED_FOR_MODEL}.get(outcome, CANCELLED_FOR_MODEL)
                self._answer_permission(session, pending.request_id, False, message)
        session.last_activity = time.monotonic()  # the stall clock restarts from the answer
        self._emit(
            {
                "type": "interrupt_resolved",
                "presetId": session.preset_id,
                "messageId": pending.message_id,
                "interruptId": pending.interrupt_id,
                "toolCallId": pending.tool_use_id,
                "outcome": outcome,
            }
        )
        if should_emit_call and call is not None:
            with session.approvals_lock:
                # If the CLI already finished and advanced status to done/failed/blocked,
                # skip emitting an outdated "running" snapshot.
                still_matches = call["status"] == next_status
            if still_matches:
                self._emit_tool_call(session, pending.tool_use_id, call)

    def _expire_approvals(self, session: PresetSession, now: float) -> None:
        with session.approvals_lock:
            old = [p for p in session.approvals.values() if now - p.created > APPROVAL_TIMEOUT_S]
            for p in old:
                session.approvals.pop(p.interrupt_id, None)
        for p in old:
            self._settle(session, p, "expired")

    def resolve_interrupt(
        self, preset_id: str, interrupt_id: str, approved: bool, remember: bool = False
    ) -> dict[str, Any]:
        """The user's answer to an approval card. Each interrupt id works once; anything
        unknown, already answered or from a session that has ended is refused (and the
        CLI then never gets an allow for it)."""
        with self._lock:
            session = self._sessions.get(preset_id)
        pending = None
        if session is not None and not session.refused:
            with session.approvals_lock:
                pending = session.approvals.pop(interrupt_id, None)
        if session is None or pending is None:
            return {"ok": False, "error": "這個請求已經結束或失效。"}
        self._settle(session, pending, "approved" if approved is True else "denied", remember=remember is True)
        return {"ok": True}

    def _keep_tool_records(self, message_id: str | None, calls: dict[str, dict[str, Any]]) -> None:
        if not message_id or not calls:
            return
        records = [
            {"kind": str(c.get("kind") or ""), "tool": str(c.get("name") or ""),
             "summary": str(c.get("summary") or ""), "status": str(c.get("status") or "")}
            for c in list(calls.values())[:TOOL_RECORDS_PER_TURN]
        ]
        with self._lock:
            self._finished_tools[message_id] = records
            while len(self._finished_tools) > TOOL_RECORD_TURNS:
                self._finished_tools.pop(next(iter(self._finished_tools)))

    def turn_tools(self, message_id: str) -> list[dict[str, str]]:
        """The tool calls of a finished turn with computer access (for its history record)."""
        with self._lock:
            return list(self._finished_tools.get(str(message_id or ""), []))

    def _handle_claude_code_event(self, session: PresetSession, event: dict[str, Any]) -> None:
        if session.refused:
            if event.get("type") == "control_request" and isinstance(event.get("request_id"), str):
                # Never leave a request open, even from a session being ended.
                self._answer_permission(session, event["request_id"], False, "This session was ended.")
            return
        ev_type = event.get("type")
        if ev_type == "rate_limit_event":
            record_claude_rate_limit(event.get("rate_limit_info") or {})
            return
        if ev_type == "control_request":
            self._claude_control_request(session, event)
            return
        if ev_type == "control_cancel_request":
            self._claude_control_cancel(session, event)
            return
        if ev_type == "system":
            if event.get("subtype") == "init":
                self._check_claude_init(session, event)
            elif event.get("subtype") == "permission_denied":
                self._claude_permission_denied(session, event)
            return
        if ev_type == "stream_event":
            inner = event.get("event") or {}
            if inner.get("type") == "content_block_start":
                block = inner.get("content_block") or {}
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    self._claude_tool_call(session, block)
            elif inner.get("type") == "content_block_delta":
                delta = inner.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    self._claude_text(session, delta["text"])
        elif ev_type == "assistant":
            content = (event.get("message") or {}).get("content") or []
            texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
            if any(texts):
                session.last_assistant_text = "".join(texts)
            for block in content:
                if isinstance(block, dict) and block.get("type") == "tool_use":
                    self._claude_tool_call(session, block)
        elif ev_type == "user":
            self._claude_tool_results(session, event)
        elif ev_type == "result":
            if not session.busy:
                return
            ok = event.get("subtype") == "success" and not event.get("is_error")
            text = str(event.get("result") or "")
            if ok and session.turn_tool_calls and session.turn_text:
                # `result` holds only the text after the last tool call; the reply on
                # screen (and so in the transcript) is every segment.
                text = "".join(session.turn_text)
            if ok:
                tokens = _token_count(
                    event.get("usage"),
                    "input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens",
                )
                self._turn_finished(session, True, text, "", tokens)
            else:
                # `result` of a failed turn is the CLI's or the API's error; the last
                # assistant text is the model's own words (logged by length only).
                raw = text
                if not raw and session.last_assistant_text:
                    raw = session.last_assistant_text
                    session.private_error = True
                    self._turn_log.make_private(session.current_message_id)
                raw = raw or "; ".join(map(str, event.get("errors") or []))
                self._turn_finished(
                    session, False, "", friendly_claude_code_error(raw or "Claude Code 執行失敗")
                )
            session.last_assistant_text = ""

    def _read_stdout(self, session: PresetSession) -> None:
        if not session.proc.stdout:
            return
        handler = (
            self._handle_claude_code_event
            if session.engine == ENGINE_CLAUDE_CODE
            else self._handle_agy_event
        )
        broken = False
        try:
            for raw_line in session.proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                # Any event (tool step, thinking, text) counts as progress for the
                # stall watchdog in _reaper_loop.
                session.last_activity = time.monotonic()
                if not isinstance(event, dict):
                    continue
                try:
                    handler(session, event)
                except Exception as exc:
                    # An update of the CLI may change a progress event: the reply goes on
                    # (its end carries the whole text). Any other event ends the session,
                    # and with computer access every one does: a call Flit did not see
                    # would get past its checks.
                    kind = event.get("type") or event.get("event")
                    if session.caps.computer or kind not in PROGRESS_EVENTS:
                        raise
                    log.warning("%s event skipped: %s (%s)", session.engine, kind, type(exc).__name__)
        except Exception as exc:
            broken = True
            # The type and place only: a message may quote the reply.
            at = traceback.extract_tb(exc.__traceback__)[-1]
            log.error("stdout reader failed (%s): %s at %s:%s", session.engine, type(exc).__name__, at.name, at.lineno)
        finally:
            if session.job is not None:
                # The CLI is gone: nothing it started may outlive it.
                session.job.terminate()
                session.job.close()
            if session.stderr_thread is not None and session.stderr_thread is not threading.current_thread():
                session.stderr_thread.join(timeout=0.3)
            with self._lock:
                is_current = self._sessions.get(session.preset_id) is session
                if is_current:
                    self._sessions.pop(session.preset_id, None)
            with session.lock:
                for tmp_file in session.temp_files:
                    try:
                        if tmp_file.exists():
                            tmp_file.unlink()
                    except Exception:
                        pass
                session.temp_files.clear()
            # The page hears about the turn first: nothing below may delay that.
            if session.busy and session.current_message_id:
                err_tail = "\n".join(session.stderr_lines[-5:]).strip()
                err_final = err_tail or "背景 AI 程序意外中斷，請再試一次。"
                if session.engine == ENGINE_CLAUDE_CODE:
                    err_final = friendly_claude_code_error(err_final)
                self._turn_finished(session, False, "", err_final)
            elif is_current and session.preset_id not in INLINE_SESSIONS:
                self._emit(
                    {
                        "type": "status",
                        "presetId": session.preset_id,
                        "statusText": "idle",
                    }
                )
            if broken:
                # Out of _sessions with nobody reading it: end it here, or it stays behind.
                self._terminate_session(session, auto_clean=self._auto_clean)
            try:
                session.proc.wait(timeout=1.0)
            except Exception:
                pass
            _close_pipes(session.proc, session.stderr_thread)

    def _write_user(
        self, session: PresetSession, payload_text: str, images: list[tuple[str, str]] | None = None
    ) -> None:
        if not session.proc.stdin:
            with session.state_lock:
                session.busy = False
                session.current_message_id = None
            raise RuntimeError("無法寫入背景 AI 程序的串流管道。")
        if session.engine == ENGINE_CLAUDE_CODE:
            line = claude_code_user_envelope(payload_text, images)
        else:
            line = json.dumps({"event": "user", "message": {"content": payload_text}}, ensure_ascii=False)
        try:
            with session.stdin_lock:  # a permission answer may be written from another thread
                session.proc.stdin.write(line + "\n")
                session.proc.stdin.flush()
        except Exception:
            with session.state_lock:
                session.busy = False
                session.current_message_id = None
            raise

    def _build_initial_instructions(
        self, system_prompt: str, engine: str = ENGINE_AGY, caps: SessionCaps = NO_CAPS
    ) -> str:
        if engine == ENGINE_CLAUDE_CODE and caps.computer:
            return self._computer_instructions(system_prompt)
        if engine == ENGINE_CLAUDE_CODE and caps.web_search:
            tool_line = (
                "Use the Read tool only for local files the user attaches (images, PDF or text), and "
                "WebSearch only when the answer needs current information."
            )
        elif engine == ENGINE_CLAUDE_CODE:
            tool_line = "Only use the Read tool if the user attaches local files (images, PDF or text) to inspect."
        elif engine == ENGINE_CODEX:
            tool_line = "Only read files from disk if the user attaches local files to inspect; never modify anything."
        elif engine in (ENGINE_CLAUDE_API, ENGINE_GEMINI_API):
            tool_line = "Attached files are included directly in the user's message."
        else:
            tool_line = (
                "Only use view_file if the user attaches local files (images, PDF, audio, video or text) to inspect."
            )
        parts = [
            "[Flit Mode Instructions]\n"
            "You are running inside a pure-chat quick window. Reply directly, concisely, and helpfully "
            "without executing shell commands or editing files. " + tool_line
        ]
        if system_prompt.strip():
            parts.append(f"[Persona / Theme Instructions]\n{system_prompt.strip()}")
        return "\n\n".join(parts)

    @staticmethod
    def _computer_instructions(system_prompt: str) -> str:
        parts = [
            "[Flit Mode Instructions]\n"
            "You are running inside Flit's quick window with access to the user's work folder, as "
            "described in your system prompt: the user approves each command and file change. Files "
            "the user attaches (images, PDF or text) are in Flit's attachment folder; read them with "
            "the Read tool."
        ]
        if system_prompt.strip():
            parts.append(f"[Persona / Theme Instructions]\n{system_prompt.strip()}")
        return "\n\n".join(parts)

    def prewarm(self, preset_id: str, system_prompt: str, model: str, caps: SessionCaps = NO_CAPS) -> None:
        """Spawn the background agy.exe process ahead of time so auth and CLI
        initialization finish before the user sends a message, with zero LLM
        round-trip and without blocking send_message. An idle process started for
        another model or other caps is replaced (its transcript replays later)."""
        _ = system_prompt
        engine = split_engine(model)[0]
        if engine == ENGINE_CLAUDE_API and preset_id not in INLINE_SESSIONS:
            # (Not for the toolbar: 5 s of importing would make its opening stutter.)
            _run_detached(self._warm_anthropic, "AnthropicWarm")
        if engine not in (ENGINE_AGY, ENGINE_CLAUDE_CODE):
            return  # API / Codex runs have no long-lived process to warm

        def _worker() -> None:
            caps_now = self._resolve_caps(model, caps)
            stale: PresetSession | None = None
            extra: PresetSession | None = None
            started = True
            # Serialize per preset without holding the global self._lock during slow
            # subprocess spawns (0.5-3 s), so other presets and Alt+E stay unblocked.
            with self._preset_lock(preset_id):
                with self._lock:
                    existing = self._sessions.get(preset_id)
                    already_warm = False
                    if existing and not existing.refused and existing.proc.poll() is None:
                        if existing.busy:
                            return
                        if existing.model == model and existing.caps == caps_now:
                            existing.last_activity = time.monotonic()
                            already_warm = True
                        else:
                            stale = self._sessions.pop(preset_id, None)
                            if existing.caps != caps_now:
                                self._grants.pop(preset_id, None)
                    elif existing is not None:
                        stale = self._sessions.pop(preset_id, None)
                if not already_warm:
                    try:
                        new_sess = self._start_session(preset_id, model, caps_now)
                    except Exception:
                        started = False
                        new_sess = None
                    if new_sess is not None:
                        with self._lock:
                            cur = self._sessions.get(preset_id)
                            if cur is None or cur.refused or cur.proc.poll() is not None:
                                self._sessions[preset_id] = new_sess
                            else:
                                extra = new_sess

            if stale is not None:
                self._terminate_session(stale, auto_clean=self._auto_clean)
            if extra is not None:
                self._terminate_session(extra, auto_clean=self._auto_clean)
            if not started:
                return

            self._emit(
                {
                    "type": "status",
                    "presetId": preset_id,
                    "statusText": "warm",
                }
            )

        threading.Thread(target=_worker, daemon=True, name=f"AgyPrewarm-{preset_id}").start()

    def _seed_external_from_transcript(self, preset_id: str, engine: str) -> None:
        """Bring this engine's own history up to the conversation on screen before its
        turn: when it is empty, or when another engine answered the newest turn (a model
        change in between), it is rebuilt from `_transcripts[preset_id]` as text. Without
        the second case, Claude API -> agy -> Claude API lost the agy turn."""
        with self._lock:
            transcript = list(self._transcripts.get(preset_id) or [])
            answered_by = self._transcript_engine.get(preset_id)
        if not transcript:
            return
        store: dict[str, list[Any]] | None = {
            ENGINE_GEMINI_API: self._api_histories,
            ENGINE_CLAUDE_API: self._claude_histories,
            ENGINE_CODEX: self._codex_histories,
        }.get(engine)
        if store is None:
            return
        if engine == ENGINE_GEMINI_API:
            rebuilt: list[Any] = [
                {"role": "user" if role == "user" else "model", "parts": [{"text": body}]}
                for role, body in transcript
            ]
        elif engine == ENGINE_CLAUDE_API:
            rebuilt = [{"role": role, "content": [{"type": "text", "text": body}]} for role, body in transcript]
        else:
            rebuilt = list(transcript)
        with self._history_lock:
            hist = store.setdefault(preset_id, [])
            if hist and answered_by in (None, engine):
                return  # already holds every turn
            hist[:] = rebuilt  # in place: a caller may already hold this list
            _trim_history(hist)

    def _record_transcript(self, preset_id: str, user_text: str, answer: str, engine: str = "") -> None:
        if not answer.strip():
            return
        with self._lock:
            transcript = self._transcripts.setdefault(preset_id, [])
            transcript.append(("user", user_text or "（附件）"))
            transcript.append(("assistant", answer))
            _trim_history(transcript)
            if engine:
                self._transcript_engine[preset_id] = engine

    def answer_known(self, preset_id: str, message_id: str, text: str, answer: str, model: str) -> bool:
        """End a turn at once with an answer Flit already has (a word looked up before): no
        engine is asked. It is part of the conversation like any other turn. An API or Codex
        engine rebuilds its history from the transcript, since no engine is named for this
        turn (`_seed_external_from_transcript`); a running CLI is told before its next
        message (`unseen`). False while the preset is still answering."""
        turn = [("user", text), ("assistant", answer)]
        with self._lock:
            session = self._sessions.get(preset_id)
            if (session is not None and session.busy) or self._dispatch_counts.get(preset_id) or preset_id in self._api_busy:
                return False
            transcript = self._transcripts.setdefault(preset_id, [])
            transcript.extend(turn)
            _trim_history(transcript)
            self._transcript_engine[preset_id] = ANSWER_KNOWN
            self._last_engine[preset_id] = split_engine(model)[0]
            if session is not None and session.first_turn_sent:
                session.unseen.extend(turn)
        self._emit({
            "type": "done", "presetId": preset_id, "messageId": message_id, "text": answer, "durationSeconds": 0,
        })
        return True

    def _warm_anthropic(self) -> None:
        """Load the SDK (5 s, 74 MB) and build the client before the first message needs
        them. Sends nothing."""
        key = self._anthropic_api_key.strip()
        if key:
            self._get_anthropic_client(key)
        else:
            import anthropic  # noqa: F401

    def _get_anthropic_client(self, key: str) -> Any:
        import anthropic

        if not key:
            # No key in Settings: the SDK reads the Console login (`ant auth login`) when
            # the client is built. Never kept, so a login made after a failed turn works
            # on the next one (a kept client went on failing until Flit restarted).
            return anthropic.Anthropic()
        with self._anthropic_client_lock:
            client = self._anthropic_clients.get(key)
            if client is None:
                client = anthropic.Anthropic(api_key=key)
                if len(self._anthropic_clients) >= 4:
                    old = self._anthropic_clients.pop(next(iter(self._anthropic_clients)))
                    try:
                        old.close()
                    except Exception:
                        pass
                self._anthropic_clients[key] = client
            return client

    def _send_via_gemini_api(
        self,
        preset_id: str,
        message_id: str,
        text: str,
        system_prompt: str,
        api_key: str,
        images: list[dict[str, Any]],
        model: str,
    ) -> None:
        cancel_ev = self._begin_external(preset_id, message_id)
        if cancel_ev is None:
            return
        self._seed_external_from_transcript(preset_id, ENGINE_GEMINI_API)
        with self._history_lock:
            history = self._api_histories.setdefault(preset_id, [])
            history_snapshot = list(history)

        user_parts: list[dict[str, Any]] = []
        for att in images:
            parsed = _parse_data_url(str(att.get("dataUrl") or ""))
            if not parsed:
                continue
            mime, raw = parsed
            if _attachment_kind(att, mime) == "text":
                # Source / text files: send as text so arbitrary text/* mime types work.
                body = raw.decode("utf-8", errors="replace")
                user_parts.append({"text": f"[附件 {att.get('name') or 'file.txt'}]\n```\n{body}\n```"})
            else:
                user_parts.append(
                    {"inlineData": {"mimeType": mime, "data": base64.b64encode(raw).decode("ascii")}}
                )
        if text.strip():
            user_parts.append({"text": text})
        user_turn: dict[str, Any] = {"role": "user", "parts": user_parts}

        def _stream() -> None:
            t0 = time.perf_counter()
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{urllib.parse.quote(model, safe='')}:streamGenerateContent?alt=sse"
            )
            body: dict[str, Any] = {
                "contents": [*history_snapshot, user_turn],
                "generationConfig": {"temperature": 0.7},
                "systemInstruction": {
                    "parts": [{"text": self._build_initial_instructions(system_prompt, ENGINE_GEMINI_API)}]
                },
            }

            req = urllib.request.Request(
                url,
                data=json.dumps(body).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": api_key.strip(),
                },
                method="POST",
            )
            acc = []
            total_tokens: int | None = None
            block_reason = ""
            finish_reason = ""
            try:
                with urllib.request.urlopen(req, timeout=45) as resp:
                    with self._lock:
                        if self._api_busy.get(preset_id) is cancel_ev:
                            self._api_closers[preset_id] = resp.close
                    if cancel_ev.is_set():
                        return
                    for raw_line in resp:
                        if cancel_ev.is_set():
                            break
                        line = raw_line.decode("utf-8", errors="replace").strip()
                        if not line.startswith("data:"):
                            continue
                        payload_str = line[5:].strip()
                        if not payload_str or payload_str == "[DONE]":
                            continue
                        try:
                            chunk = json.loads(payload_str)
                        except json.JSONDecodeError:
                            continue
                        usage = chunk.get("usageMetadata") or {}
                        if isinstance(usage.get("totalTokenCount"), int):
                            total_tokens = usage["totalTokenCount"]
                        feedback = chunk.get("promptFeedback") or {}
                        if feedback.get("blockReason"):
                            block_reason = str(feedback["blockReason"])
                        candidates = chunk.get("candidates") or []
                        if not candidates:
                            continue
                        finish_reason = str(candidates[0].get("finishReason") or "") or finish_reason
                        parts = (candidates[0].get("content") or {}).get("parts") or []
                        for part in parts:
                            if part.get("thought") is True:
                                continue
                            delta = part.get("text")
                            if delta:
                                acc.append(delta)
                                self._emit(
                                    {
                                        "type": "delta",
                                        "presetId": preset_id,
                                        "messageId": message_id,
                                        "text": delta,
                                    }
                                )
                if cancel_ev.is_set():
                    return
                full_text = "".join(acc)
                incomplete = gemini_cut(finish_reason, block_reason)
                if not full_text and incomplete:
                    code = block_reason or finish_reason
                    self._emit(
                        {
                            "type": "error",
                            "presetId": preset_id,
                            "messageId": message_id,
                            "error": f"Gemini API 未回傳內容（原因：{CUT_KINDS[incomplete]}{f'，{code}' if code else ''}）。",
                        }
                    )
                    return
                if full_text:
                    with self._history_lock:
                        history.append(user_turn)
                        history.append({"role": "model", "parts": [{"text": full_text}]})
                        _trim_history(history)
                    self._record_transcript(preset_id, text, full_text, ENGINE_GEMINI_API)
                self._emit(
                    {
                        "type": "done",
                        "presetId": preset_id,
                        "messageId": message_id,
                        "text": full_text,
                        "durationSeconds": round(time.perf_counter() - t0, 2),
                        "totalTokens": total_tokens,
                        "incomplete": incomplete,
                    }
                )
            except urllib.error.HTTPError as err:
                try:
                    err_body = err.read().decode("utf-8", errors="replace")[:300]
                finally:
                    try:
                        err.close()
                    except Exception:
                        pass
                if cancel_ev.is_set():
                    return
                self._emit(
                    {
                        "type": "error",
                        "presetId": preset_id,
                        "messageId": message_id,
                        "error": f"Gemini API 錯誤 ({err.code})：{err_body}",
                    }
                )
            except Exception as exc:
                if cancel_ev.is_set():
                    return
                self._emit(
                    {
                        "type": "error",
                        "presetId": preset_id,
                        "messageId": message_id,
                        "error": f"Gemini API 連線失敗：{exc}",
                    }
                )
            finally:
                self._end_external(preset_id, cancel_ev)

        threading.Thread(target=_stream, daemon=True, name=f"GeminiApi-{preset_id}").start()

    # ------------------------------------------------------------------ #
    # Claude API / Codex (no long-lived process)
    # ------------------------------------------------------------------ #

    def _run_claude_api(
        self,
        model: str,
        system: str,
        history: list[dict[str, Any]],
        user_content: list[dict[str, Any]],
        cancel_ev: threading.Event,
        on_delta: Callable[[str], None],
        on_done: Callable[[str, float, Any, str], None],
        on_error: Callable[[str], None],
        preset_id: str = "",
    ) -> None:
        """One streamed Messages API turn. Appends the turn to `history` on success."""
        try:
            import anthropic
        except ImportError:
            on_error("尚未安裝 anthropic 套件，請重新執行 install.ps1 後再試。")
            return

        key = self._anthropic_api_key.strip()
        model, effort = split_effort(model)
        t0 = time.perf_counter()
        user_turn = {"role": "user", "content": user_content}
        takes_effort, model_max = claude_api_limits(model)
        with self._history_lock:
            history_snapshot = list(history)
        params: dict[str, Any] = {
            "model": model,
            "max_tokens": min(64000, model_max) if model_max else 64000,
            "system": system,
            "messages": [*history_snapshot, user_turn],
            "cache_control": {"type": "ephemeral"},
        }
        if takes_effort:
            params["output_config"] = {"effort": effort}
        try:
            client = self._get_anthropic_client(key)
            # Server-side refusal fallback, routed by refusal category. "default" is valid
            # for every model: one without fallback models simply runs alone.
            with client.beta.messages.stream(
                **params, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
            ) as stream:
                if preset_id:
                    with self._lock:
                        if self._api_busy.get(preset_id) is cancel_ev:
                            self._api_closers[preset_id] = stream.close
                for chunk in stream.text_stream:
                    if cancel_ev.is_set():
                        return
                    on_delta(chunk)
                if cancel_ev.is_set():
                    return
                final = stream.get_final_message()
        except anthropic.AuthenticationError:
            if not cancel_ev.is_set():
                on_error(
                    "Claude API 驗證失敗：請在「設定 → 模型與金鑰」填入 Anthropic 金鑰，"
                    "或在終端機執行 `ant auth login` 登入 Claude Console。"
                )
            return
        except anthropic.PermissionDeniedError as exc:
            if not cancel_ev.is_set():
                on_error(f"Claude API 權限不足：{exc.message}")
            return
        except anthropic.NotFoundError:
            if not cancel_ev.is_set():
                on_error(f"這個 API 帳號無法使用模型 {model}。")
            return
        except anthropic.RateLimitError:
            if not cancel_ev.is_set():
                on_error("Claude API 已達速率上限，請稍後再試。")
            return
        except anthropic.APIStatusError as exc:
            if not cancel_ev.is_set():
                on_error(f"Claude API 錯誤（{exc.status_code}）：{exc.message}")
            return
        except anthropic.APIConnectionError:
            if not cancel_ev.is_set():
                on_error("無法連線到 Claude API，請檢查網路或 Proxy 設定。")
            return
        except anthropic.AnthropicError as exc:
            if not cancel_ev.is_set():
                on_error(
                    f"Claude API 無法使用：{exc}\n請在「設定 → 模型與金鑰」填入 Anthropic 金鑰，或執行 `ant auth login`。"
                )
            return
        except TypeError as exc:
            if cancel_ev.is_set():
                return
            if "authentication" in str(exc).lower():
                on_error(
                    "尚未設定 Claude API 金鑰：請在「設定 → 模型與金鑰」填入 Anthropic 金鑰，"
                    "或在終端機執行 `ant auth login` 登入 Claude Console。"
                )
                return
            log.exception("claude api turn failed")
            on_error(f"Claude API 呼叫失敗：{exc}")
            return
        except Exception as exc:  # unexpected SDK / parameter error
            if cancel_ev.is_set():
                return
            log.exception("claude api turn failed")
            on_error(f"Claude API 呼叫失敗：{exc}")
            return

        if cancel_ev.is_set():
            return
        if final.stop_reason == "refusal":
            details = getattr(final, "stop_details", None)
            category = getattr(details, "category", None) if details else None
            on_error(f"模型拒絕回答這個請求{f'（{category}）' if category else ''}。")
            return
        text = "".join(getattr(b, "text", "") for b in final.content if getattr(b, "type", "") == "text")
        incomplete = claude_cut(final.stop_reason)
        if incomplete and not text.strip():
            # Cut before its first word (still thinking): nothing to show or to go on from.
            on_error(f"Claude API 未回傳內容（原因：{CUT_KINDS[incomplete]}）。")
            return
        # Keep the assistant turn exactly as returned (thinking / fallback blocks included).
        with self._history_lock:
            history.append(user_turn)
            history.append(
                {"role": "assistant", "content": [b.model_dump(mode="json", exclude_none=True) for b in final.content]}
            )
            _trim_history(history)
        usage = getattr(final, "usage", None)
        tokens = None
        if usage is not None:
            tokens = sum(
                int(getattr(usage, k, 0) or 0)
                for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
            )
        on_done(text, round(time.perf_counter() - t0, 2), tokens, incomplete)

    def _run_codex(
        self,
        run_key: str,
        model: str,
        prompt: str,
        image_paths: list[str],
        cancel_ev: threading.Event,
        on_delta: Callable[[str], None],
        on_done: Callable[[str, float, Any], None],
        on_error: Callable[[str], None],
    ) -> None:
        """One `codex exec --json` run. Codex reports whole messages, not token deltas."""
        exe = find_codex_executable()
        if not exe:
            on_error("找不到 Codex，請安裝 Codex App 或 codex CLI。")
            return
        model, effort = split_effort(model)
        scratch = str(get_scratch_dir())
        t0 = time.perf_counter()
        self._last_spawn_at = time.monotonic()
        try:
            proc = subprocess.Popen(
                codex_command(exe, model, scratch, image_paths, effort),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                cwd=scratch,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                creationflags=CREATE_NO_WINDOW,
                startupinfo=_hidden_startupinfo(),
            )
        except Exception as exc:
            on_error(f"無法啟動 Codex：{exc}")
            return
        with self._lock:
            self._codex_procs[run_key] = proc
        stderr_lines: list[str] = []

        def _drain_stderr() -> None:
            try:
                for ln in proc.stderr or []:
                    if ln.strip():
                        stderr_lines.append(ln.strip())
                        del stderr_lines[:-20]
            except Exception:
                pass

        stderr_thread = threading.Thread(target=_drain_stderr, daemon=True, name="CodexStderr")
        stderr_thread.start()
        last_activity = [time.monotonic()]
        stalled = [False]
        done_watch = threading.Event()

        def _stall_watchdog() -> None:
            while not done_watch.wait(timeout=15.0):
                if cancel_ev.is_set():
                    _kill_quietly(proc)
                    return
                if time.monotonic() - last_activity[0] > STALL_TIMEOUT_S:
                    stalled[0] = True
                    _kill_quietly(proc)
                    return

        threading.Thread(target=_stall_watchdog, daemon=True, name="CodexWatchdog").start()
        texts: list[str] = []
        err: str | None = None
        tokens = None
        try:
            if proc.stdin:
                proc.stdin.write(prompt)
                proc.stdin.close()
            for raw in proc.stdout or []:
                last_activity[0] = time.monotonic()
                if cancel_ev.is_set():
                    break
                ev = parse_codex_line(raw.strip())
                if not isinstance(ev, dict):
                    continue
                kind = ev.get("type")
                if kind == "item.completed":
                    item = ev.get("item")
                    piece = item.get("text") if isinstance(item, dict) else None
                    if piece and isinstance(piece, str) and item.get("type") == "agent_message":
                        on_delta(("\n\n" if texts else "") + piece)
                        texts.append(piece)
                elif kind == "turn.completed":
                    tokens = _token_count(ev.get("usage"), "input_tokens", "output_tokens")
                elif kind == "turn.failed":
                    why = ev.get("error")
                    err = str((why.get("message") if isinstance(why, dict) else why) or err or "Codex 執行失敗")
                elif kind == "error":
                    err = str(ev.get("message") or err or "Codex 執行失敗")
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                _kill_quietly(proc)
                try:
                    proc.wait(timeout=2)
                except Exception:
                    pass
        except Exception as exc:
            err = str(exc)
            _kill_quietly(proc)  # nobody reads it any more
        finally:
            done_watch.set()
            with self._lock:
                if self._codex_procs.get(run_key) is proc:
                    self._codex_procs.pop(run_key, None)
            stderr_thread.join(timeout=0.3)
            _close_pipes(proc, stderr_thread)

        if cancel_ev.is_set():
            return
        if stalled[0]:
            on_error("回覆逾時（超過 5 分鐘沒有任何進度），已中止。請再試一次。")
            return
        full = "\n\n".join(texts)
        if not full:
            # An `error` event alone is not a failed turn (Codex reports a reconnect that
            # way and then answers): it is the reason only when no answer came.
            tail = "\n".join(stderr_lines[-4:])
            on_error(friendly_codex_error(err or tail or "Codex 沒有回傳內容"))
            return
        on_done(full, round(time.perf_counter() - t0, 2), tokens)

    def _chat_callbacks(self, preset_id: str, message_id: str, on_success: Callable[[str], None] | None = None):
        def on_delta(delta: str) -> None:
            self._emit({"type": "delta", "presetId": preset_id, "messageId": message_id, "text": delta})

        def on_done(text: str, elapsed: float, tokens: Any, incomplete: str = "") -> None:
            if on_success is not None:
                on_success(text)
            self._emit(
                {
                    "type": "done",
                    "presetId": preset_id,
                    "messageId": message_id,
                    "text": text,
                    "durationSeconds": elapsed,
                    "totalTokens": tokens,
                    "incomplete": incomplete,
                }
            )

        def on_error(msg: str) -> None:
            self._emit({"type": "error", "presetId": preset_id, "messageId": message_id, "error": msg})

        return on_delta, on_done, on_error

    def _begin_external(self, preset_id: str, message_id: str) -> threading.Event | None:
        """Mark an API / Codex turn as running. Returns None (after reporting the error)
        when this preset already has one: two overlapping turns would share and corrupt
        the same history, and the first to end would clear the busy flag early."""
        cancel_ev = threading.Event()
        with self._lock:
            if preset_id in self._api_busy:
                busy = True
            else:
                busy = False
                self._api_busy[preset_id] = cancel_ev
                self._api_cancel[preset_id] = cancel_ev
        if busy:
            self._emit({"type": "error", "presetId": preset_id, "messageId": message_id, "error": _BUSY_ERROR})
            return None
        return cancel_ev

    def _end_external(self, preset_id: str, cancel_ev: threading.Event | None = None) -> None:
        with self._lock:
            if cancel_ev is None or self._api_busy.get(preset_id) is cancel_ev:
                self._api_busy.pop(preset_id, None)
                self._api_closers.pop(preset_id, None)
            if cancel_ev is None or self._api_cancel.get(preset_id) is cancel_ev:
                self._api_cancel.pop(preset_id, None)

    def _send_via_claude_api(
        self,
        preset_id: str,
        message_id: str,
        text: str,
        system_prompt: str,
        model: str,
        attachments: list[dict[str, Any]],
    ) -> None:
        cancel_ev = self._begin_external(preset_id, message_id)
        if cancel_ev is None:
            return
        self._seed_external_from_transcript(preset_id, ENGINE_CLAUDE_API)
        with self._history_lock:
            history = self._claude_histories.setdefault(preset_id, [])
        raw_model = split_engine(model)[1]
        system = self._build_initial_instructions(system_prompt, ENGINE_CLAUDE_API)
        content = _claude_api_user_content(text, attachments)
        on_delta, on_done, on_error = self._chat_callbacks(
            preset_id, message_id, lambda ans: self._record_transcript(preset_id, text, ans, ENGINE_CLAUDE_API)
        )

        def _run() -> None:
            try:
                self._run_claude_api(
                    raw_model, system, history, content, cancel_ev, on_delta, on_done, on_error, preset_id=preset_id
                )
            finally:
                self._end_external(preset_id, cancel_ev)

        threading.Thread(target=_run, daemon=True, name=f"ClaudeApi-{preset_id}").start()

    def _send_via_codex(
        self,
        preset_id: str,
        message_id: str,
        text: str,
        system_prompt: str,
        model: str,
        attachments: list[dict[str, Any]],
    ) -> None:
        cancel_ev = self._begin_external(preset_id, message_id)
        if cancel_ev is None:
            return
        self._seed_external_from_transcript(preset_id, ENGINE_CODEX)
        with self._history_lock:
            history = self._codex_histories.setdefault(preset_id, [])
            history_snapshot = list(history)
        raw_model = split_engine(model)[1]

        def _run() -> None:
            saved: list[tuple[Path, str, str]] = []
            try:
                saved = _save_temp_attachments(attachments)
                images = [str(p) for p, kind, _n in saved if kind == "image"]
                others = [item for item in saved if item[1] != "image"]
                user_block = _attachment_prompt(others, text, "唯讀方式") if others else text
                if images:
                    user_block = f"（已附上 {len(images)} 張圖片）\n{user_block}"
                prompt = self._build_initial_instructions(system_prompt, ENGINE_CODEX)
                if history_snapshot:
                    prompt += f"\n\n[Conversation so far]\n{_codex_transcript(history_snapshot)}"
                prompt += f"\n\n[User Message]\n{user_block}"

                def _remember(answer: str) -> None:
                    with self._history_lock:
                        history.append(("user", text or "（附件）"))
                        history.append(("assistant", answer))
                        _trim_history(history)
                    self._record_transcript(preset_id, text, answer, ENGINE_CODEX)

                on_delta, on_done, on_error = self._chat_callbacks(preset_id, message_id, _remember)
                self._run_codex(preset_id, raw_model, prompt, images, cancel_ev, on_delta, on_done, on_error)
            finally:
                for path, _k, _n in saved:
                    try:
                        path.unlink()
                    except Exception:
                        pass
                self._end_external(preset_id, cancel_ev)

        threading.Thread(target=_run, daemon=True, name=f"Codex-{preset_id}").start()

    def _run_inline_external(
        self,
        engine: str,
        prompt_text: str,
        system_prompt: str,
        model: str,
        cancel_event: threading.Event,
        on_complete: Callable[[str, str | None], None],
        on_delta: Callable[[str], None] | None,
        pictures: list[dict[str, Any]],
    ) -> None:
        """Selection-action turn on the Claude API or Codex (fresh, history-free)."""
        raw_model = split_engine(model)[1]
        codex_key = f"__inline_codex__:{secrets.token_hex(4)}"

        def _delta(d: str) -> None:
            if on_delta is not None and not cancel_event.is_set():
                on_delta(d)

        def _done(text: str, _elapsed: float, _tokens: Any, incomplete: str = "") -> None:
            if cancel_event.is_set():
                return
            if not text.strip():
                on_complete("", "模型未回傳文字")
            else:
                on_complete(text.strip(), cut_note(incomplete) if incomplete else None)

        def _error(msg: str) -> None:
            if not cancel_event.is_set():
                on_complete("", msg)

        def _run() -> None:
            if engine == ENGINE_CLAUDE_API:
                system = self._build_initial_instructions(system_prompt, ENGINE_CLAUDE_API)
                content = _claude_api_user_content(prompt_text, pictures)
                self._run_claude_api(raw_model, system, [], content, cancel_event, _delta, _done, _error)
            else:
                prompt = (
                    self._build_initial_instructions(system_prompt, ENGINE_CODEX)
                    + f"\n\n[Inline Replacement Task]\n{prompt_text}"
                )
                saved: list[tuple[Path, str, str]] = []
                try:
                    saved = _save_temp_attachments(pictures)
                    paths = [str(p) for p, _kind, _n in saved]
                    self._run_codex(codex_key, raw_model, prompt, paths, cancel_event, _delta, _done, _error)
                except OSError as exc:
                    _error(str(exc))
                finally:
                    for path, _k, _n in saved:
                        try:
                            path.unlink()
                        except OSError:
                            pass

        threading.Thread(target=_run, daemon=True, name=f"Inline-{engine}").start()

    def send_message(
        self,
        preset_id: str,
        message_id: str,
        text: str,
        system_prompt: str,
        model: str,
        auto_clean: bool = True,
        gemini_api_key: str = "",
        images: list[dict[str, Any]] | None = None,
        caps: SessionCaps = NO_CAPS,
    ) -> None:
        img_list = images or []
        text, system_prompt = whole_text(text), whole_text(system_prompt)
        engine = split_engine(model)[0]
        self._turn_log.start(message_id, preset_id, model, private=caps != NO_CAPS)
        if engine == ENGINE_GEMINI_API and not (gemini_api_key or "").strip():
            self._emit({"type": "error", "presetId": preset_id, "messageId": message_id, "error": "尚未設定 Gemini API 金鑰：請到「設定 → 模型與金鑰」填入 Gemini 金鑰，或改用其他模型。"})
            return
        with self._lock:
            self._last_engine[preset_id] = engine
            if self._cleared is not None and self._cleared.preset_id == preset_id:
                self._cleared = None  # a new conversation has begun in its place
        if engine == ENGINE_CLAUDE_API:
            self._send_via_claude_api(preset_id, message_id, text, system_prompt, model, img_list)
            return
        if engine == ENGINE_CODEX:
            self._send_via_codex(preset_id, message_id, text, system_prompt, model, img_list)
            return
        if engine == ENGINE_GEMINI_API:
            self._send_via_gemini_api(
                preset_id, message_id, text, system_prompt, gemini_api_key, img_list,
                model=split_engine(model)[1],
            )
            return

        with self._lock:
            self._dispatch_counts[preset_id] = self._dispatch_counts.get(preset_id, 0) + 1
            stop_mark = self._stop_marks.get(preset_id, 0)

        def _stopped() -> bool:
            """Stop, clear or restore came after this turn was sent (hold self._lock)."""
            return self._stop_marks.get(preset_id, 0) != stop_mark

        def _dispatch() -> None:
            saved_files: list[tuple[Path, str, str]] = []
            try:
                caps_now = self._resolve_caps(model, caps)
                stale: PresetSession | None = None
                session: PresetSession | None = None
                start_error: Exception | None = None
                busy_elsewhere = False
                need_new = False
                with self._preset_lock(preset_id):
                    with self._lock:
                        if _stopped():
                            return
                        existing = self._sessions.get(preset_id)
                        if existing is not None and existing.busy and not existing.refused and existing.proc.poll() is None:
                            # Never kill a busy session just because model/caps changed mid-turn.
                            busy_elsewhere = True
                        else:
                            need_new = (
                                existing is None
                                or existing.refused
                                or existing.proc.poll() is not None
                                or existing.model != model
                                or existing.caps != caps_now
                            )
                            if need_new:
                                stale = self._sessions.pop(preset_id, None)
                                if stale is not None and stale.caps != caps_now:
                                    self._grants.pop(preset_id, None)
                            else:
                                session = existing
                    if need_new:
                        # Spawn outside self._lock so other presets & Alt+E never block.
                        try:
                            session = self._start_session(preset_id, model, caps_now)
                        except Exception as exc:
                            start_error = exc  # raised below, once the old process is ended
                        else:
                            with self._lock:
                                self._sessions[preset_id] = session
                if stale is not None:
                    # Outside the lock: proc.wait() can take seconds.
                    self._terminate_session(stale, auto_clean=auto_clean)
                if busy_elsewhere:
                    # Outside every lock: _emit waits for the UI thread, which may itself
                    # be waiting for self._lock (a toolbar action) and would never answer.
                    self._emit(
                        {
                            "type": "error",
                            "presetId": preset_id,
                            "messageId": message_id,
                            "error": _BUSY_ERROR,
                        }
                    )
                    return
                if start_error is not None:
                    raise start_error
                assert session is not None

                with session.lock:
                    if session.busy:
                        self._emit(
                            {
                                "type": "error",
                                "presetId": preset_id,
                                "messageId": message_id,
                                "error": _BUSY_ERROR,
                            }
                        )
                        return

                    with self._lock:
                        if _stopped():
                            return  # (the process stays, idle: it has been sent nothing)
                        earlier = list(self._transcripts.get(preset_id) or [])
                    saved_files = _save_temp_attachments(img_list)
                    session.temp_files.extend(path for path, _kind, _name in saved_files)
                    tool = "Read 工具" if session.engine == ENGINE_CLAUDE_CODE else "view_file"
                    user_block = _attachment_prompt(saved_files, text, tool)

                    first_turn = not session.first_turn_sent
                    if first_turn:
                        payload_text = self._build_initial_instructions(
                            system_prompt, session.engine, session.caps
                        )
                        if earlier:
                            payload_text += f"\n\n[Conversation so far]\n{_codex_transcript(earlier)}"
                        payload_text += f"\n\n[User Message]\n{user_block}"
                    elif session.unseen:
                        payload_text = (
                            f"[Also said in this conversation]\n{_codex_transcript(session.unseen)}"
                            f"\n\n[User Message]\n{user_block}"
                        )
                    else:
                        payload_text = user_block

                    # Checked and marked busy in one step under self._lock: a stop either
                    # came before (the turn is dropped) or finds a busy session to end.
                    with self._lock:
                        if _stopped():
                            return
                        with session.state_lock:
                            session.reset_turn()
                            session.busy = True
                            session.current_message_id = message_id
                            session.current_user_text = text
                            session.turn_start_time = time.perf_counter()
                            session.last_activity = time.monotonic()
                        session.first_turn_sent = True
                        session.unseen.clear()
                    self._write_user(session, payload_text)
            except Exception as exc:
                with self._lock:
                    stopped = _stopped()
                if stopped:
                    return  # the user stopped it: a write to the ended process is no error
                self._emit(
                    {
                        "type": "error",
                        "presetId": preset_id,
                        "messageId": message_id,
                        "error": str(exc),
                    }
                )
            finally:
                with self._lock:
                    rem = self._dispatch_counts.get(preset_id, 1) - 1
                    if rem <= 0:
                        self._dispatch_counts.pop(preset_id, None)
                    else:
                        self._dispatch_counts[preset_id] = rem

        threading.Thread(target=_dispatch, daemon=True, name=f"AgySend-{preset_id}").start()

    def run_inline_oneshot(
        self,
        prompt_text: str,
        system_prompt: str,
        model: str,
        gemini_api_key: str,
        cancel_event: threading.Event,
        on_complete: Callable[[str, str | None], None],
        on_delta: Callable[[str], None] | None = None,
        keep_standby: bool = True,
        images: list[dict[str, Any]] | None = None,
        run_id: str = INLINE_RUN,
    ) -> None:
        """Execute a silent background AI turn for in-place text replacement without
        touching the user's visible Flit conversation history. `on_delta`
        receives streamed text chunks (agy path) as they arrive. `images` are attachments
        (a boxed part of the screen): in the message itself where the engine takes them
        there (Claude Code answers about 1 s sooner than when it reads a file first).
        `on_complete` gets (text, None), ("", error), or a text and an error together: an
        answer the API cut short, which must never replace the user's text. `run_id`:
        INLINE_RUN_2 runs beside the run just started instead of taking its place, and ends
        with it; INLINE_RUN_CHAT has nothing to do with the toolbar's runs."""
        standby_id = INLINE_STANDBY_2 if run_id == INLINE_RUN_2 else INLINE_STANDBY
        of_chat = run_id == INLINE_RUN_CHAT
        pictures = list(images or [])
        prompt_text, system_prompt = whole_text(prompt_text), whole_text(system_prompt)
        served: dict[str, PresetSession] = {}
        report = on_complete

        def on_complete(text: str, err: str | None) -> None:
            if err:
                sess = served.get("session")
                private = sess is not None and sess.private_error
                log.warning("inline run failed: %s", f"({len(err)} chars, not logged)" if private else _one_line(err))
            report(text, err)

        engine = split_engine(model)[0]
        if engine in (ENGINE_CLAUDE_API, ENGINE_CODEX):
            self._run_inline_external(engine, prompt_text, system_prompt, model, cancel_event, on_complete, on_delta, pictures)
            return

        if engine == ENGINE_GEMINI_API and not (gemini_api_key or "").strip():
            on_complete("", "尚未設定 Gemini API 金鑰：請到「設定 → 模型與金鑰」填入 Gemini 金鑰，或改用其他模型。")
            return
        if engine == ENGINE_GEMINI_API:
            api_model = split_engine(model)[1]

            def _run_api() -> None:
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{urllib.parse.quote(api_model, safe='')}:generateContent"
                )
                body: dict[str, Any] = {
                    "contents": [{"role": "user", "parts": [*_gemini_images(pictures), {"text": prompt_text}]}],
                    "generationConfig": {"temperature": 0.4},
                }
                if system_prompt.strip():
                    body["systemInstruction"] = {"parts": [{"text": system_prompt.strip()}]}
                req = urllib.request.Request(
                    url,
                    data=json.dumps(body).encode("utf-8"),
                    headers={
                        "Content-Type": "application/json",
                        "x-goog-api-key": gemini_api_key.strip(),
                    },
                    method="POST",
                )
                try:
                    with urllib.request.urlopen(req, timeout=30) as resp:
                        if cancel_event.is_set():
                            return
                        data = json.loads(resp.read().decode("utf-8", errors="replace"))
                        cands = data.get("candidates") or []
                        parts = ((cands[0].get("content") or {}).get("parts") or []) if cands else []
                        text_out = "".join(str(p.get("text") or "") for p in parts).strip()
                        incomplete = gemini_cut(
                            cands[0].get("finishReason") if cands else "",
                            (data.get("promptFeedback") or {}).get("blockReason"),
                        )
                        if not cancel_event.is_set():
                            if not text_out:
                                why = f"（原因：{CUT_KINDS[incomplete]}）" if incomplete else ""
                                on_complete("", f"模型未回傳文字{why}")
                            else:
                                on_complete(text_out, cut_note(incomplete) if incomplete else None)
                except Exception as exc:
                    if not cancel_event.is_set():
                        on_complete("", f"API 連線失敗：{exc}")

            threading.Thread(target=_run_api, daemon=True, name="InlineGeminiApi").start()
            return

        msg_id = f"{CHAT_RUN_PREFIX if of_chat else 'inline-'}{int(time.time() * 1000)}-{secrets.token_hex(3)}"

        def _cb(resp_text: str, err: str | None) -> None:
            # The run session is single-use: discard it once the turn is over.
            sess = served.get("session")
            if sess is not None:
                self._retire_inline_run(sess)
            if not cancel_event.is_set():
                on_complete(resp_text, err)

        with self._lock:
            old_second = None
            if run_id == INLINE_RUN:
                self._inline_gen += 1
                old_second = self._sessions.pop(INLINE_RUN_2, None)
            run_gen = self._inline_gen
            self._inline_callbacks[msg_id] = _cb
            if on_delta is not None:
                def _dcb(delta: str) -> None:
                    if not cancel_event.is_set():
                        on_delta(delta)

                self._inline_delta_callbacks[msg_id] = _dcb

        if old_second is not None:
            self._retire_inline_run(old_second)

        def _dispatch_inline() -> None:
            source = "standby"
            session: PresetSession | None = None
            stale: list[PresetSession] = []

            def _retire_stale() -> None:
                for old in stale:
                    threading.Thread(
                        target=self._terminate_session,
                        args=(old, self._auto_clean),
                        daemon=True,
                        name="InlineRetire",
                    ).start()
                stale.clear()

            try:
                with self._preset_lock(run_id):
                    with self._lock:
                        standby = self._sessions.pop(standby_id, None)
                    usable = (
                        standby is not None
                        and not standby.refused
                        and standby.proc.poll() is None
                        and standby.model == model
                        and standby.caps == NO_CAPS  # the selection toolbar never searches
                        and not standby.busy
                    )
                    if usable:
                        session = standby
                    else:
                        if standby is not None:
                            stale.append(standby)
                        # Spawn outside self._lock so chat turns stay responsive.
                        session = self._start_session(run_id, model)
                        source = "cold-spawn"
                    with self._lock:
                        if cancel_event.is_set() or (not of_chat and self._inline_gen != run_gen):
                            stale.append(session)
                            session = None
                        else:
                            session.preset_id = run_id
                            previous_run = self._sessions.get(run_id)
                            if previous_run is not None and previous_run is not session:
                                stale.append(previous_run)
                            self._sessions[run_id] = session
                            served["session"] = session
                log.info("inline dispatch: session=%s model=%s", source, model)
                _retire_stale()
                # Refill the standby right away so the next action is warm too.
                if keep_standby:
                    self.prewarm(standby_id, "", model)

                if session is None or cancel_event.is_set():
                    with self._lock:
                        self._inline_callbacks.pop(msg_id, None)
                        self._inline_delta_callbacks.pop(msg_id, None)
                    if session is not None:
                        self._retire_inline_run(session)
                    return

                with session.lock:
                    inline_images: list[tuple[str, str]] = []
                    task = prompt_text
                    if session.engine == ENGINE_CLAUDE_CODE:
                        inline_images = _base64_images(pictures)
                    elif pictures:
                        saved = _save_temp_attachments(pictures)
                        session.temp_files.extend(path for path, _kind, _name in saved)
                        task = _attachment_prompt(saved, prompt_text)
                    # Fresh conversation every time (rotation), so always send the
                    # compact instructions together with the task.
                    payload_text = (
                        self._build_initial_instructions(system_prompt, session.engine)
                        + f"\n\n[Inline Replacement Task]\n{task}"
                    )
                    session.first_turn_sent = True
                    with session.state_lock:
                        session.reset_turn()
                        session.busy = True
                        session.current_message_id = msg_id
                        session.turn_start_time = time.perf_counter()
                        session.last_activity = time.monotonic()
                    if inline_images:
                        self._write_user(session, payload_text, inline_images)
                    else:
                        self._write_user(session, payload_text)
            except Exception as exc:
                _retire_stale()  # (a standby set aside before the new process failed to start)
                with self._lock:
                    self._inline_callbacks.pop(msg_id, None)
                    self._inline_delta_callbacks.pop(msg_id, None)
                if session is not None:
                    self._retire_inline_run(session)
                if not cancel_event.is_set():
                    on_complete("", str(exc))

        threading.Thread(target=_dispatch_inline, daemon=True, name="InlineAgySend").start()

    def _retire_inline_run(self, session: PresetSession) -> None:
        """Terminate a single-use inline run session once its turn has finished."""
        with self._lock:
            if self._sessions.get(session.preset_id) is session:
                self._sessions.pop(session.preset_id, None)
        threading.Thread(
            target=self._terminate_session,
            args=(session, self._auto_clean),
            daemon=True,
            name="InlineRetire",
        ).start()

    def cancel_inline(self, expected_gen: int | None = None) -> None:
        """Abort the running inline action. The warm standby stays untouched."""
        with self._lock:
            if expected_gen is not None and self._inline_gen != expected_gen:
                return
            self._inline_gen += 1
            for callbacks in (self._inline_callbacks, self._inline_delta_callbacks):
                for key in [k for k in callbacks if not k.startswith(CHAT_RUN_PREFIX)]:
                    del callbacks[key]
            sessions = [self._sessions.pop(pid, None) for pid in (INLINE_RUN, INLINE_RUN_2)]
            codex_keys = [k for k in self._codex_procs if k.startswith("__inline_codex__")]
            codex_procs = [self._codex_procs.pop(k) for k in codex_keys]
        for proc in codex_procs:
            _kill_quietly(proc)
        for session in sessions:
            if session:
                self._terminate_session(session, auto_clean=self._auto_clean)

    def _terminate_session(self, session: PresetSession, auto_clean: bool) -> None:
        with session.state_lock:
            session.busy = False
            session.current_message_id = None
        for pending in self._take_approvals(session):
            # The process is going away: no answer, the card just closes.
            self._settle(session, pending, "cancelled", answer=False)
        cid = session.conversation_id
        with session.lock:
            for tmp_file in session.temp_files:
                try:
                    if tmp_file.exists():
                        tmp_file.unlink()
                except Exception:
                    pass
            session.temp_files.clear()
        with session.stdin_lock:
            try:
                stdin = getattr(session.proc, "stdin", None)
                if stdin:
                    stdin.close()
            except Exception:
                pass
        if session.job is not None:
            # The CLI and every program it started, at once.
            session.job.terminate()
        try:
            if session.proc.poll() is None:
                session.proc.terminate()
                try:
                    session.proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    session.proc.kill()
                    try:
                        session.proc.wait(timeout=2.0)
                    except Exception:
                        pass
        except Exception:
            pass
        # stdout / stderr are closed by the thread that reads them, once the process is
        # gone (_read_stdout): closing a pipe another thread is reading waits for that
        # read, which never returns while a program the CLI started still holds the pipe.
        if session.job is not None:
            session.job.close()
        if auto_clean and cid:
            clean_conversation_async(cid)

    def stop_generation(self, preset_id: str, auto_clean: bool = True) -> None:
        self._turn_log.stopped(preset_id)
        with self._lock:
            # A turn sent but not yet written to a process is dropped by this (_dispatch).
            self._stop_marks[preset_id] = self._stop_marks.get(preset_id, 0) + 1
            ev = self._api_cancel.get(preset_id)
            if ev:
                ev.set()
            closer = self._api_closers.pop(preset_id, None)
            self._api_busy.pop(preset_id, None)
            session = self._sessions.pop(preset_id, None)
            codex_proc = self._codex_procs.pop(preset_id, None)
        if closer is not None:
            # Not on this thread: closing a response another thread is reading waits for
            # that read, up to the request's timeout while the model is silent (the page
            # awaits stop_generation). The cancel event already ends the turn.
            _run_detached(closer, "ApiClose")
        if codex_proc is not None:
            _kill_quietly(codex_proc)
        if session:
            self._terminate_session(session, auto_clean=auto_clean)

    def switch_model(self, preset_id: str, auto_clean: bool = True) -> None:
        """Retire the current idle process for `preset_id` so the next turn (or prewarm)
        uses the newly selected model while preserving all conversation context."""
        stale: PresetSession | None = None
        with self._lock:
            session = self._sessions.get(preset_id)
            if session is not None and not session.busy:
                stale = self._sessions.pop(preset_id, None)
        if stale is not None:
            self._terminate_session(stale, auto_clean=auto_clean)

    def clear_session(self, preset_id: str, auto_clean: bool = True, undo_id: str = "") -> None:
        """Forget the preset's conversation. With an `undo_id`, what every engine knew of it
        is kept in memory for CLEARED_KEEP_S, so undo_clear can put it back; the same id
        again (an empty chat cleared once more) keeps the one already there for longer."""
        # Stop running streams FIRST so a racing _turn_finished cannot repopulate
        # _transcripts or histories after they are cleared.
        self.stop_generation(preset_id, auto_clean=auto_clean)
        with self._history_lock:
            gemini = self._api_histories.pop(preset_id, None)
            claude = self._claude_histories.pop(preset_id, None)
            codex = self._codex_histories.pop(preset_id, None)
        with self._lock:
            transcript = self._transcripts.pop(preset_id, None)
            transcript_engine = self._transcript_engine.pop(preset_id, None)
            last_engine = self._last_engine.pop(preset_id, None)
            self._grants.pop(preset_id, None)  # (what was allowed does not come back)
            if not undo_id:
                return
            now = time.monotonic()
            kept = self._cleared
            if kept is not None and (kept.preset_id, kept.undo_id) == (preset_id, undo_id):
                kept.at = now
                return
            self._cleared = ClearedConversation(
                preset_id, undo_id, now, transcript, transcript_engine, last_engine, gemini, claude, codex
            )

    def undo_clear(self, preset_id: str, undo_id: str) -> bool:
        """Put back the conversation clear_session kept under `undo_id`, in every engine's
        history. False when it is gone, or when the preset has gone on without it. A CLI
        engine reads it from the transcript: its new process has been sent nothing yet."""
        with self._lock:
            kept = self._cleared
            if kept is None or (kept.preset_id, kept.undo_id) != (preset_id, undo_id):
                return False
            self._cleared = None
            if time.monotonic() - kept.at > CLEARED_KEEP_S or self._transcripts.get(preset_id):
                return False
            if kept.transcript:
                self._transcripts[preset_id] = kept.transcript
            if kept.transcript_engine is not None:
                self._transcript_engine[preset_id] = kept.transcript_engine
            if kept.last_engine is not None:
                self._last_engine[preset_id] = kept.last_engine
        with self._history_lock:
            if kept.gemini:
                self._api_histories[preset_id] = kept.gemini
            if kept.claude:
                self._claude_histories[preset_id] = kept.claude
            if kept.codex:
                self._codex_histories[preset_id] = kept.codex
        return True

    def last_user_text(self, preset_id: str) -> str:
        with self._lock:
            return next((body for role, body in reversed(self._transcripts.get(preset_id) or []) if role == "user"), "")

    def drop_last_turn(self, preset_id: str, auto_clean: bool = True) -> bool:
        """Forget the preset's newest finished exchange (the page is regenerating it).
        Only the history of the engine that answered it changes. For agy / Claude Code
        the process still remembers it, so it is ended: the next turn starts a new one
        and replays the shortened transcript."""
        with self._lock:
            engine = self._last_engine.get(preset_id)
        stores: dict[str, dict[str, list[Any]]] = {
            ENGINE_GEMINI_API: self._api_histories,
            ENGINE_CLAUDE_API: self._claude_histories,
            ENGINE_CODEX: self._codex_histories,
        }
        if engine in stores:
            with self._history_lock:
                dropped = _pop_last_pair(stores[engine].get(preset_id) or [])
            with self._lock:
                _pop_last_pair(self._transcripts.get(preset_id) or [])
            return dropped
        stale: PresetSession | None = None
        if engine is None:
            # Restored conversation with no turn sent yet: every store holds it.
            with self._history_lock:
                for store in stores.values():
                    _pop_last_pair(store.get(preset_id) or [])
        with self._lock:
            dropped = _pop_last_pair(self._transcripts.get(preset_id) or [])
            session = self._sessions.get(preset_id)
            if session is not None and not session.busy:
                stale = self._sessions.pop(preset_id)
        if stale is not None:
            self._terminate_session(stale, auto_clean=auto_clean)
        return dropped

    def restore_context(self, preset_id: str, turns: list[dict[str, Any]], auto_clean: bool = True) -> int:
        """Start the preset over with an earlier conversation (history records) as its
        context, in every engine's history shape. Returns the number of turns restored."""
        self.clear_session(preset_id, auto_clean=auto_clean)
        pairs = _text_turns(turns)
        gemini: list[dict[str, Any]] = []
        claude: list[dict[str, Any]] = []
        plain: list[tuple[str, str]] = []
        for user, answer in pairs:
            gemini += [{"role": "user", "parts": [{"text": user}]}, {"role": "model", "parts": [{"text": answer}]}]
            claude += [
                {"role": "user", "content": [{"type": "text", "text": user}]},
                {"role": "assistant", "content": [{"type": "text", "text": answer}]},
            ]
            plain += [("user", user), ("assistant", answer)]
        if pairs:
            with self._history_lock:
                self._api_histories[preset_id] = gemini
                self._claude_histories[preset_id] = claude
                self._codex_histories[preset_id] = list(plain)
            with self._lock:
                self._transcripts[preset_id] = list(plain)
        return len(pairs)

    def cleanup_all(self, auto_clean: bool = True) -> None:
        self._stop_reaper.set()
        with self._lock:
            for ev in self._api_cancel.values():
                ev.set()
            closers = list(self._api_closers.values())
            self._api_closers.clear()
            self._cleared = None
            self._transcripts.clear()
            self._transcript_engine.clear()
            self._last_engine.clear()
            self._grants.clear()
            codex_procs = list(self._codex_procs.values())
            self._codex_procs.clear()
            self._api_busy.clear()
            self._dispatch_counts.clear()
            sessions = list(self._sessions.values())
            self._sessions.clear()
        with self._history_lock:
            self._api_histories.clear()
            self._claude_histories.clear()
            self._codex_histories.clear()
        for closer in closers:
            _run_detached(closer, "ApiClose")  # (never waits on a read: Flit is exiting)
        with self._anthropic_client_lock:
            for client in self._anthropic_clients.values():
                try:
                    client.close()
                except Exception:
                    pass
            self._anthropic_clients.clear()
        for proc in codex_procs:
            _kill_quietly(proc)
        for session in sessions:
            self._terminate_session(session, auto_clean=auto_clean)
