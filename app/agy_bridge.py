from __future__ import annotations

import base64
import json
import re
import logging
import os
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from engines import (
    CLAUDE_API_FALLBACK_MODELS,
    ENGINE_AGY,
    ENGINE_CLAUDE_API,
    ENGINE_CLAUDE_CODE,
    ENGINE_CODEX,
    ENGINE_GEMINI_API,
    claude_code_command,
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
)
from storage import get_scratch_dir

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

FALLBACK_MODELS = [
    {"slug": "gemini-4-hydrogen-low", "label": "Gemini 4 Hydrogen (Low)"},
    {"slug": "gemini-4-hydrogen-medium", "label": "Gemini 4 Hydrogen (Medium)"},
    {"slug": "gemini-4-hydrogen-high", "label": "Gemini 4 Hydrogen (High)"},
    {"slug": "gemini-4-neon-medium", "label": "Gemini 4 Neon (Medium)"},
    {"slug": "gemini-4-neon-high", "label": "Gemini 4 Neon (High)"},
    {"slug": "claude-sonnet-5-5-medium", "label": "Claude Sonnet 5.5 (Medium)"},
]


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
    """agy's model list; empty without the agy CLI (Flit then offers the other engines)."""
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
        if res.returncode != 0:
            return FALLBACK_MODELS
        models: list[dict[str, str]] = []
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line or "\t" not in line:
                continue
            slug, label = line.split("\t", 1)
            slug = slug.strip()
            label = label.strip()
            if slug and label and not slug.startswith("Fetching"):
                models.append({"slug": slug, "label": label})
        return models or FALLBACK_MODELS
    except Exception:
        return FALLBACK_MODELS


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


def _purge_stale_attachments(max_age_s: float = 86400.0) -> None:
    """Attachments are deleted with their session, but a killed process (e.g. the
    plugin-update restart) leaves them behind; drop anything older than a day."""
    cutoff = time.time() - max_age_s
    try:
        for path in get_scratch_dir().glob("paste_*"):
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


def _kill_quietly(proc: subprocess.Popen[str]) -> None:
    try:
        if proc.poll() is None:
            proc.kill()
    except Exception:
        pass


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
    for role, body in history[-20:]:
        who = "User" if role == "user" else "Assistant"
        lines.append(f"{who}: {body}")
    return "\n\n".join(lines)



# Abort a busy turn after this many seconds without any output from the CLI.
STALL_TIMEOUT_S = 300
# Replayed API / Codex history: most recent turns kept, attachments only in the newest.
HISTORY_MAX_TURNS = 20
_BUSY_ERROR = "目前這個主題仍在回覆中，請稍候或先點擊停止。"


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
    # The user's text of the running turn, kept so a finished turn can join the transcript.
    current_user_text: str = ""


# Inline (selection action) sessions rotate: "__inline__" is a fresh, pre-initialised
# standby agy process; when an action runs it is promoted to "__inline_run__" and a new
# standby is spawned right away. Every action therefore starts on a clean conversation
# (agy re-sends ~2K extra context tokens per accumulated turn) without paying the ~3.6s
# process start-up, and the finished run is discarded.
INLINE_STANDBY = "__inline__"
INLINE_RUN = "__inline_run__"


def _one_line(text: str, limit: int = 300) -> str:
    flat = " ".join(str(text or "").split())
    return flat if len(flat) <= limit else flat[: limit - 1] + "…"


class TurnLog:
    """Logs each chat turn's outcome and timing from the events sent to the page.
    Records engine, model, timings and reply length; never the prompt or reply text.
    Error messages are logged (one line, capped): they are Flit's own text or the
    engine's stderr tail, which is what a failure report needs."""

    MAX_OPEN = 50

    def __init__(self) -> None:
        self._turns: dict[str, dict[str, Any]] = {}
        self._stopped: list[str] = []
        self._lock = threading.Lock()

    def start(self, message_id: str, preset_id: str, model: str) -> None:
        if not message_id:
            return
        with self._lock:
            if len(self._turns) >= self.MAX_OPEN:
                self._turns.pop(next(iter(self._turns)))
            self._turns[message_id] = {
                "preset": preset_id, "model": model, "t0": time.perf_counter(), "first": None,
            }

    def observe(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        if kind not in ("delta", "done", "error"):
            return
        mid = str(event.get("messageId") or "")
        with self._lock:
            turn = self._turns.get(mid)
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
        if kind == "done":
            log.info(
                "chat turn ok [%s]: first_token=%s done=%s chars=%d",
                model, first, took, len(str(event.get("text") or "")),
            )
        else:
            log.warning("chat turn failed [%s] after %s: %s", model, took, _one_line(str(event.get("error") or "")))

    def stopped(self, preset_id: str) -> None:
        with self._lock:
            mids = [m for m, t in self._turns.items() if t["preset"] == preset_id]
            turns = [self._turns.pop(m) for m in mids]
            # The killed process may still report an error for this turn: not a failure.
            self._stopped.extend(mids)
            del self._stopped[: -self.MAX_OPEN]
        for turn in turns:
            log.info("chat turn stopped by user [%s] after %.2fs", turn["model"], time.perf_counter() - turn["t0"])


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
        self._api_busy: set[str] = set()
        self._dispatching: set[str] = set()
        self._claude_histories: dict[str, list[dict[str, Any]]] = {}
        self._anthropic_api_key = ""
        self._codex_histories: dict[str, list[tuple[str, str]]] = {}
        self._codex_procs: dict[str, subprocess.Popen[str]] = {}
        # agy / Claude Code turns as plain text, replayed into the first message of a new
        # process (after stop, idle reclaim, a model change or a restored conversation) so
        # the engine's context always matches the conversation on screen.
        self._transcripts: dict[str, list[tuple[str, str]]] = {}
        # Engine of each preset's latest chat turn: decides which history drop_last_turn edits.
        self._last_engine: dict[str, str] = {}
        self._inline_callbacks: dict[str, Callable[[str, str | None], None]] = {}
        self._inline_delta_callbacks: dict[str, Callable[[str], None]] = {}
        self._lock = threading.Lock()
        # monotonic time of the most recent agy.exe spawn; used by the hide-on-blur
        # guard to ignore console-host focus flashes during CLI start-up.
        self._last_spawn_at = 0.0
        self._stop_reaper = threading.Event()
        threading.Thread(target=self._reaper_loop, daemon=True, name="FlitReaper").start()
        threading.Thread(target=_purge_stale_attachments, daemon=True, name="ScratchPurge").start()

    def has_active_streams(self) -> bool:
        # Without the lock: the UI thread asks (hide on blur), and the lock is held while
        # a session's process starts (_start_session: a PATH search and a 300 MB
        # executable, long on a hard disk or under a virus scan), which froze the window.
        # Each read is atomic under the GIL and list() copies the dict in one step; a
        # read a moment stale is fine for deciding whether to hide.
        if self._api_busy or self._dispatching:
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
            minutes = self._idle_reclaim_minutes
            cutoff = now - (minutes * 60.0) if minutes > 0 else float("-inf")
            to_reap: list[PresetSession] = []
            stalled: list[PresetSession] = []
            with self._lock:
                for pid, sess in list(self._sessions.items()):
                    if sess.busy:
                        # A turn with no output at all for this long is a hung CLI:
                        # without this it stays busy forever and blocks hide-on-blur.
                        if now - sess.last_activity > STALL_TIMEOUT_S:
                            stalled.append(self._sessions.pop(pid))
                        continue
                    if pid == INLINE_STANDBY:
                        # The single standby inline process is the selection-action fast
                        # path; reclaiming it would bring back the ~3.6s cold start.
                        continue
                    if sess.last_activity < cutoff:
                        to_reap.append(self._sessions.pop(pid))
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

    def _start_session(self, preset_id: str, model: str) -> PresetSession:
        engine, raw_model = split_engine(model)
        if engine == ENGINE_CLAUDE_CODE:
            exe = find_claude_executable()
            if not exe:
                raise RuntimeError("找不到 Claude Code（claude）。請先安裝：npm i -g @anthropic-ai/claude-code")
            alias, effort = split_effort(raw_model or "claude-sonnet-5-5")
            cmd = claude_code_command(exe, alias or "claude-sonnet-5-5", effort)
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
                cmd.extend(["--model", raw_model])
                if raw_model.endswith("-low"):
                    cmd.extend(["--effort", "low"])
            suppress_agy_auto_update()
        else:
            raise RuntimeError(f"引擎 {engine} 不使用常駐程序")

        env = os.environ.copy()
        env["PYTHONUTF8"] = "1"

        self._last_spawn_at = time.monotonic()
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(get_scratch_dir()),
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            creationflags=CREATE_NO_WINDOW,
            startupinfo=_hidden_startupinfo(),
        )

        session = PresetSession(preset_id=preset_id, model=model, proc=proc, engine=engine)
        threading.Thread(
            target=self._read_stderr,
            args=(session,),
            daemon=True,
            name=f"AgyStderr-{preset_id}",
        ).start()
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
        if session.preset_id in (INLINE_STANDBY, INLINE_RUN):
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
        session.last_activity = time.monotonic()
        msg_id = session.current_message_id
        elapsed = (
            round(time.perf_counter() - session.turn_start_time, 2)
            if session.turn_start_time > 0
            else fallback_elapsed
        )
        session.busy = False
        session.current_message_id = None
        session.turn_start_time = 0.0

        self._inline_delta_callbacks.pop(msg_id or "", None)
        cb = self._inline_callbacks.pop(msg_id or "", None)
        if cb is not None:
            try:
                cb(text if ok else "", None if ok else err)
            except Exception:
                pass
            return
        if ok:
            user_text, session.current_user_text = session.current_user_text, ""
            if session.preset_id not in (INLINE_STANDBY, INLINE_RUN) and text.strip():
                with self._lock:
                    transcript = self._transcripts.setdefault(session.preset_id, [])
                    transcript.append(("user", user_text or "（附件）"))
                    transcript.append(("assistant", text))
                    _trim_history(transcript)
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
            status = res.get("status")
            if status == "SUCCESS":
                usage = res.get("usage") or {}
                self._turn_finished(
                    session, True, res.get("response", ""), "",
                    usage.get("total_tokens"), res.get("duration_seconds"),
                )
            else:
                err_msg = res.get("error") or f"執行未成功（狀態：{status}）"
                self._turn_finished(session, False, "", err_msg)

    def _handle_claude_code_event(self, session: PresetSession, event: dict[str, Any]) -> None:
        ev_type = event.get("type")
        if ev_type == "rate_limit_event":
            record_claude_rate_limit(event.get("rate_limit_info") or {})
            return
        if ev_type == "stream_event":
            inner = event.get("event") or {}
            if inner.get("type") == "content_block_delta":
                delta = inner.get("delta") or {}
                if delta.get("type") == "text_delta" and delta.get("text"):
                    self._turn_delta(session, delta["text"])
        elif ev_type == "assistant":
            content = (event.get("message") or {}).get("content") or []
            texts = [c.get("text", "") for c in content if isinstance(c, dict) and c.get("type") == "text"]
            if any(texts):
                session.last_assistant_text = "".join(texts)
        elif ev_type == "result":
            if not session.busy:
                return
            ok = event.get("subtype") == "success" and not event.get("is_error")
            text = str(event.get("result") or "")
            usage = event.get("usage") or {}
            tokens = None
            if usage:
                tokens = sum(
                    int(usage.get(k) or 0)
                    for k in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
                )
            if ok:
                self._turn_finished(session, True, text, "", tokens or None)
            else:
                raw = text or session.last_assistant_text or "; ".join(map(str, event.get("errors") or []))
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
        try:
            for raw_line in session.proc.stdout:
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                # Any event (tool step, thinking, text) counts as progress for the
                # stall watchdog in _reaper_loop.
                session.last_activity = time.monotonic()
                if isinstance(event, dict):
                    handler(session, event)
        except Exception:
            log.exception("stdout reader failed (%s)", session.engine)
        finally:
            if session.busy and session.current_message_id:
                err_tail = "\n".join(session.stderr_lines[-5:]).strip()
                err_final = err_tail or "背景 AI 程序意外中斷，請再試一次。"
                if session.engine == ENGINE_CLAUDE_CODE:
                    err_final = friendly_claude_code_error(err_final)
                self._turn_finished(session, False, "", err_final)
            else:
                with self._lock:
                    is_current = self._sessions.get(session.preset_id) is session
                    if is_current:
                        self._sessions.pop(session.preset_id, None)
                if is_current:
                    self._emit(
                        {
                            "type": "status",
                            "presetId": session.preset_id,
                            "statusText": "idle",
                        }
                    )

    def _write_user(self, session: PresetSession, payload_text: str) -> None:
        if not session.proc.stdin:
            session.busy = False
            raise RuntimeError("無法寫入背景 AI 程序的串流管道。")
        if session.engine == ENGINE_CLAUDE_CODE:
            line = claude_code_user_envelope(payload_text)
        else:
            line = json.dumps({"event": "user", "message": {"content": payload_text}}, ensure_ascii=False)
        session.proc.stdin.write(line + "\n")
        session.proc.stdin.flush()

    def _build_initial_instructions(self, system_prompt: str, engine: str = ENGINE_AGY) -> str:
        if engine == ENGINE_CLAUDE_CODE:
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

    def prewarm(self, preset_id: str, system_prompt: str, model: str) -> None:
        """Spawn the background agy.exe process ahead of time so auth and CLI
        initialization finish before the user sends a message, with zero LLM
        round-trip and without blocking send_message."""
        _ = system_prompt
        if split_engine(model)[0] not in (ENGINE_AGY, ENGINE_CLAUDE_CODE):
            return  # API / Codex runs have no long-lived process to warm

        def _worker() -> None:
            # _emit and _terminate_session block (UI-thread Invoke / proc.wait), so
            # they must run after the lock is released: the UI thread takes the same
            # lock in has_active_streams() and would deadlock against them.
            stale: PresetSession | None = None
            with self._lock:
                existing = self._sessions.get(preset_id)
                already_warm = False
                if existing and existing.proc.poll() is None:
                    if existing.busy:
                        return
                    if existing.model == model:
                        existing.last_activity = time.monotonic()
                        already_warm = True
                    else:
                        stale = self._sessions.pop(preset_id, None)
                if not already_warm:
                    try:
                        self._sessions[preset_id] = self._start_session(preset_id, model)
                    except Exception:
                        return

            if stale is not None:
                self._terminate_session(stale, auto_clean=self._auto_clean)

            self._emit(
                {
                    "type": "status",
                    "presetId": preset_id,
                    "statusText": "warm",
                }
            )

        threading.Thread(target=_worker, daemon=True, name=f"AgyPrewarm-{preset_id}").start()

    def _send_via_gemini_api(
        self,
        preset_id: str,
        message_id: str,
        text: str,
        system_prompt: str,
        api_key: str,
        images: list[dict[str, Any]],
        model: str = "gemini-2.5-flash",
    ) -> None:
        cancel_ev = self._begin_external(preset_id, message_id)
        if cancel_ev is None:
            return
        history = self._api_histories.setdefault(preset_id, [])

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
        history.append(user_turn)

        def _stream() -> None:
            t0 = time.perf_counter()
            url = (
                "https://generativelanguage.googleapis.com/v1beta/models/"
                f"{urllib.parse.quote(model or 'gemini-2.5-flash', safe='')}:streamGenerateContent?alt=sse"
            )
            body: dict[str, Any] = {
                "contents": history,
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
            try:
                with urllib.request.urlopen(req, timeout=45) as resp:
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
                        candidates = chunk.get("candidates") or []
                        if not candidates:
                            continue
                        parts = (candidates[0].get("content") or {}).get("parts") or []
                        for part in parts:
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
                    # Stopped: the page already closed the bubble; a partial answer
                    # must not become context (or history) for the next turn.
                    if history and history[-1] is user_turn:
                        history.pop()
                    return
                full_text = "".join(acc)
                if full_text:
                    history.append({"role": "model", "parts": [{"text": full_text}]})
                    _trim_history(history)
                elif history and history[-1] is user_turn:
                    history.pop()
                self._emit(
                    {
                        "type": "done",
                        "presetId": preset_id,
                        "messageId": message_id,
                        "text": full_text,
                        "durationSeconds": round(time.perf_counter() - t0, 2),
                        "totalTokens": total_tokens,
                    }
                )
            except urllib.error.HTTPError as err:
                err_body = err.read().decode("utf-8", errors="replace")[:300]
                if history and history[-1] is user_turn:
                    history.pop()
                self._emit(
                    {
                        "type": "error",
                        "presetId": preset_id,
                        "messageId": message_id,
                        "error": f"Gemini API 錯誤 ({err.code})：{err_body}",
                    }
                )
            except Exception as exc:
                if history and history[-1] is user_turn:
                    history.pop()
                self._emit(
                    {
                        "type": "error",
                        "presetId": preset_id,
                        "messageId": message_id,
                        "error": f"Gemini API 連線失敗：{exc}",
                    }
                )
            finally:
                self._end_external(preset_id)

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
        on_done: Callable[[str, float, Any], None],
        on_error: Callable[[str], None],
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
        params: dict[str, Any] = {
            "model": model,
            "max_tokens": 64000,
            "system": system,
            "messages": [*history, user_turn],
            "output_config": {"effort": effort},
            "cache_control": {"type": "ephemeral"},
        }
        try:
            client = anthropic.Anthropic(api_key=key) if key else anthropic.Anthropic()
            if model in CLAUDE_API_FALLBACK_MODELS:
                # Server-side refusal fallback, routed by refusal category.
                stream_cm = client.beta.messages.stream(
                    **params, betas=["server-side-fallback-2026-07-01"], fallbacks="default"
                )
            else:
                stream_cm = client.messages.stream(**params)
            with stream_cm as stream:
                for chunk in stream.text_stream:
                    if cancel_ev.is_set():
                        return
                    on_delta(chunk)
                final = stream.get_final_message()
        except anthropic.AuthenticationError:
            on_error(
                "Claude API 驗證失敗：請在「設定 → 一般」填入 Anthropic API Key，"
                "或在終端機執行 `ant auth login` 登入 Claude Console。"
            )
            return
        except anthropic.PermissionDeniedError as exc:
            on_error(f"Claude API 權限不足：{exc.message}")
            return
        except anthropic.NotFoundError:
            on_error(f"這個 API 帳號無法使用模型 {model}。")
            return
        except anthropic.RateLimitError:
            on_error("Claude API 已達速率上限，請稍後再試。")
            return
        except anthropic.APIStatusError as exc:
            on_error(f"Claude API 錯誤（{exc.status_code}）：{exc.message}")
            return
        except anthropic.APIConnectionError:
            on_error("無法連線到 Claude API，請檢查網路或 Proxy 設定。")
            return
        except anthropic.AnthropicError as exc:
            on_error(
                f"Claude API 無法使用：{exc}\n請在「設定 → 一般」填入 Anthropic API Key，或執行 `ant auth login`。"
            )
            return
        except TypeError as exc:
            if "authentication" in str(exc).lower():
                on_error(
                    "尚未設定 Claude API 金鑰：請在「設定 → 一般」填入 Anthropic API Key，"
                    "或在終端機執行 `ant auth login` 登入 Claude Console。"
                )
                return
            log.exception("claude api turn failed")
            on_error(f"Claude API 呼叫失敗：{exc}")
            return
        except Exception as exc:  # unexpected SDK / parameter error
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
        # Keep the assistant turn exactly as returned (thinking / fallback blocks included).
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
        on_done(text, round(time.perf_counter() - t0, 2), tokens)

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

        threading.Thread(target=_drain_stderr, daemon=True, name="CodexStderr").start()
        texts: list[str] = []
        err: str | None = None
        tokens = None
        try:
            if proc.stdin:
                proc.stdin.write(prompt)
                proc.stdin.close()
            for raw in proc.stdout or []:
                if cancel_ev.is_set():
                    break
                ev = parse_codex_line(raw.strip())
                if not isinstance(ev, dict):
                    continue
                kind = ev.get("type")
                if kind == "item.completed":
                    item = ev.get("item") or {}
                    if item.get("type") == "agent_message" and item.get("text"):
                        piece = item["text"]
                        on_delta(("\n\n" if texts else "") + piece)
                        texts.append(piece)
                elif kind == "turn.completed":
                    usage = ev.get("usage") or {}
                    tokens = int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0) or None
                elif kind == "turn.failed":
                    err = str((ev.get("error") or {}).get("message") or err or "Codex 執行失敗")
                elif kind == "error":
                    err = str(ev.get("message") or err or "Codex 執行失敗")
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                _kill_quietly(proc)
        except Exception as exc:
            err = str(exc)
        finally:
            with self._lock:
                if self._codex_procs.get(run_key) is proc:
                    self._codex_procs.pop(run_key, None)

        if cancel_ev.is_set():
            return
        full = "\n\n".join(texts)
        if not full:
            tail = "\n".join(stderr_lines[-4:])
            on_error(friendly_codex_error(err or tail or "Codex 沒有回傳內容"))
            return
        on_done(full, round(time.perf_counter() - t0, 2), tokens)

    def _chat_callbacks(self, preset_id: str, message_id: str, on_success: Callable[[str], None] | None = None):
        def on_delta(delta: str) -> None:
            self._emit({"type": "delta", "presetId": preset_id, "messageId": message_id, "text": delta})

        def on_done(text: str, elapsed: float, tokens: Any) -> None:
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
                }
            )

        def on_error(msg: str) -> None:
            self._emit({"type": "error", "presetId": preset_id, "messageId": message_id, "error": msg})

        return on_delta, on_done, on_error

    def _begin_external(self, preset_id: str, message_id: str) -> threading.Event | None:
        """Mark an API / Codex turn as running. Returns None (after reporting the error)
        when this preset already has one: two overlapping turns would share and corrupt
        the same history, and the first to end would clear the busy flag early."""
        with self._lock:
            if preset_id in self._api_busy:
                busy = True
            else:
                busy = False
                self._api_busy.add(preset_id)
        if busy:
            self._emit({"type": "error", "presetId": preset_id, "messageId": message_id, "error": _BUSY_ERROR})
            return None
        cancel_ev = threading.Event()
        self._api_cancel[preset_id] = cancel_ev
        return cancel_ev

    def _end_external(self, preset_id: str) -> None:
        with self._lock:
            self._api_busy.discard(preset_id)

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
        history = self._claude_histories.setdefault(preset_id, [])
        raw_model = split_engine(model)[1]
        system = self._build_initial_instructions(system_prompt, ENGINE_CLAUDE_API)
        content = _claude_api_user_content(text, attachments)
        on_delta, on_done, on_error = self._chat_callbacks(preset_id, message_id)

        def _run() -> None:
            try:
                self._run_claude_api(raw_model, system, history, content, cancel_ev, on_delta, on_done, on_error)
            finally:
                self._end_external(preset_id)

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
        history = self._codex_histories.setdefault(preset_id, [])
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
                if history:
                    prompt += f"\n\n[Conversation so far]\n{_codex_transcript(history)}"
                prompt += f"\n\n[User Message]\n{user_block}"

                def _remember(answer: str) -> None:
                    history.append(("user", text))
                    history.append(("assistant", answer))
                    _trim_history(history)

                on_delta, on_done, on_error = self._chat_callbacks(preset_id, message_id, _remember)
                self._run_codex(preset_id, raw_model, prompt, images, cancel_ev, on_delta, on_done, on_error)
            finally:
                for path, _k, _n in saved:
                    try:
                        path.unlink()
                    except Exception:
                        pass
                self._end_external(preset_id)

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
    ) -> None:
        """Selection-action turn on the Claude API or Codex (fresh, history-free)."""
        raw_model = split_engine(model)[1]

        def _delta(d: str) -> None:
            if on_delta is not None and not cancel_event.is_set():
                on_delta(d)

        def _done(text: str, _elapsed: float, _tokens: Any) -> None:
            if not cancel_event.is_set():
                on_complete(text.strip(), None if text.strip() else "模型未回傳文字")

        def _error(msg: str) -> None:
            if not cancel_event.is_set():
                on_complete("", msg)

        def _run() -> None:
            if engine == ENGINE_CLAUDE_API:
                system = self._build_initial_instructions(system_prompt, ENGINE_CLAUDE_API)
                content = [{"type": "text", "text": prompt_text}]
                self._run_claude_api(raw_model, system, [], content, cancel_event, _delta, _done, _error)
            else:
                prompt = (
                    self._build_initial_instructions(system_prompt, ENGINE_CODEX)
                    + f"\n\n[Inline Replacement Task]\n{prompt_text}"
                )
                self._run_codex("__inline_codex__", raw_model, prompt, [], cancel_event, _delta, _done, _error)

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
    ) -> None:
        img_list = images or []
        engine = split_engine(model)[0]
        self._turn_log.start(message_id, preset_id, model)
        self._last_engine[preset_id] = engine
        if engine == ENGINE_CLAUDE_API:
            self._send_via_claude_api(preset_id, message_id, text, system_prompt, model, img_list)
            return
        if engine == ENGINE_CODEX:
            self._send_via_codex(preset_id, message_id, text, system_prompt, model, img_list)
            return
        if engine == ENGINE_GEMINI_API and not (gemini_api_key or "").strip():
            self._emit({"type": "error", "presetId": preset_id, "messageId": message_id, "error": "尚未設定 Gemini API 金鑰：請到 設定 → 一般 → Gemini API Key 填入，或改用其他模型。"})
            return
        if engine == ENGINE_GEMINI_API:
            self._send_via_gemini_api(
                preset_id, message_id, text, system_prompt, gemini_api_key, img_list,
                model=split_engine(model)[1],
            )
            return

        with self._lock:
            self._dispatching.add(preset_id)

        def _dispatch() -> None:
            try:
                stale: PresetSession | None = None
                with self._lock:
                    session = self._sessions.get(preset_id)
                    need_new = (
                        session is None
                        or session.proc.poll() is not None
                        or session.model != model
                    )
                    if need_new:
                        stale = self._sessions.pop(preset_id, None)
                        session = self._start_session(preset_id, model)
                        self._sessions[preset_id] = session
                if stale is not None:
                    # Outside the lock: proc.wait() can take seconds.
                    self._terminate_session(stale, auto_clean=auto_clean)

                saved_files = _save_temp_attachments(img_list)

                with session.lock:
                    if session.busy:
                        self._emit(
                            {
                                "type": "error",
                                "presetId": preset_id,
                                "messageId": message_id,
                                "error": "目前這個主題仍在回覆中，請稍候或先點擊停止。",
                            }
                        )
                        return

                    session.temp_files.extend(path for path, _kind, _name in saved_files)
                    tool = "Read 工具" if session.engine == ENGINE_CLAUDE_CODE else "view_file"
                    user_block = _attachment_prompt(saved_files, text, tool)

                    if not session.first_turn_sent:
                        with self._lock:
                            earlier = list(self._transcripts.get(preset_id) or [])
                        payload_text = self._build_initial_instructions(system_prompt, session.engine)
                        if earlier:
                            payload_text += f"\n\n[Conversation so far]\n{_codex_transcript(earlier)}"
                        payload_text += f"\n\n[User Message]\n{user_block}"
                        session.first_turn_sent = True
                    else:
                        payload_text = user_block

                    session.busy = True
                    session.current_message_id = message_id
                    session.current_user_text = text
                    session.turn_start_time = time.perf_counter()
                    session.last_activity = time.monotonic()
                    self._write_user(session, payload_text)
            except Exception as exc:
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
                    self._dispatching.discard(preset_id)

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
    ) -> None:
        """Execute a silent background AI turn for in-place text replacement without
        touching the user's visible Flit conversation history. `on_delta`
        receives streamed text chunks (agy path) as they arrive."""

        engine = split_engine(model)[0]
        if engine in (ENGINE_CLAUDE_API, ENGINE_CODEX):
            self._run_inline_external(engine, prompt_text, system_prompt, model, cancel_event, on_complete, on_delta)
            return

        if engine == ENGINE_GEMINI_API and not (gemini_api_key or "").strip():
            on_complete("", "尚未設定 Gemini API 金鑰：請到 設定 → 一般 → Gemini API Key 填入，或改用其他模型。")
            return
        if engine == ENGINE_GEMINI_API:
            api_model = split_engine(model)[1] or "gemini-2.5-flash"

            def _run_api() -> None:
                url = (
                    "https://generativelanguage.googleapis.com/v1beta/models/"
                    f"{urllib.parse.quote(api_model, safe='')}:generateContent"
                )
                body: dict[str, Any] = {
                    "contents": [{"role": "user", "parts": [{"text": prompt_text}]}],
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
                        if not cancel_event.is_set():
                            on_complete(text_out, None if text_out else "模型未回傳文字")
                except Exception as exc:
                    if not cancel_event.is_set():
                        on_complete("", f"API 連線失敗：{exc}")

            threading.Thread(target=_run_api, daemon=True, name="InlineGeminiApi").start()
            return

        msg_id = f"inline-{int(time.time() * 1000)}"

        served: dict[str, PresetSession] = {}

        def _cb(resp_text: str, err: str | None) -> None:
            # The run session is single-use: discard it once the turn is over.
            sess = served.get("session")
            if sess is not None:
                self._retire_inline_run(sess)
            if not cancel_event.is_set():
                on_complete(resp_text, err)

        self._inline_callbacks[msg_id] = _cb
        if on_delta is not None:
            def _dcb(delta: str) -> None:
                if not cancel_event.is_set():
                    on_delta(delta)

            self._inline_delta_callbacks[msg_id] = _dcb

        def _dispatch_inline() -> None:
            source = "standby"
            try:
                stale: list[PresetSession] = []
                with self._lock:
                    session = self._sessions.pop(INLINE_STANDBY, None)
                    usable = (
                        session is not None
                        and session.proc.poll() is None
                        and session.model == model
                        and not session.busy
                    )
                    if not usable:
                        if session is not None:
                            stale.append(session)
                        session = self._start_session(INLINE_RUN, model)
                        source = "cold-spawn"
                    session.preset_id = INLINE_RUN
                    previous_run = self._sessions.get(INLINE_RUN)
                    if previous_run is not None and previous_run is not session:
                        stale.append(previous_run)
                    self._sessions[INLINE_RUN] = session
                    served["session"] = session
                log.info("inline dispatch: session=%s model=%s", source, model)
                for old in stale:
                    threading.Thread(
                        target=self._terminate_session,
                        args=(old, self._auto_clean),
                        daemon=True,
                        name="InlineRetire",
                    ).start()
                # Refill the standby right away so the next action is warm too.
                if keep_standby:
                    self.prewarm(INLINE_STANDBY, "", model)

                if cancel_event.is_set():
                    self._inline_callbacks.pop(msg_id, None)
                    self._inline_delta_callbacks.pop(msg_id, None)
                    return

                with session.lock:
                    # Fresh conversation every time (rotation), so always send the
                    # compact instructions together with the task.
                    payload_text = (
                        self._build_initial_instructions(system_prompt, session.engine)
                        + f"\n\n[Inline Replacement Task]\n{prompt_text}"
                    )
                    session.first_turn_sent = True
                    session.busy = True
                    session.current_message_id = msg_id
                    session.turn_start_time = time.perf_counter()
                    session.last_activity = time.monotonic()
                    self._write_user(session, payload_text)
            except Exception as exc:
                self._inline_callbacks.pop(msg_id, None)
                self._inline_delta_callbacks.pop(msg_id, None)
                if not cancel_event.is_set():
                    on_complete("", str(exc))

        threading.Thread(target=_dispatch_inline, daemon=True, name="InlineAgySend").start()

    def _retire_inline_run(self, session: PresetSession) -> None:
        """Terminate a single-use inline run session once its turn has finished."""
        with self._lock:
            if self._sessions.get(INLINE_RUN) is session:
                self._sessions.pop(INLINE_RUN, None)
        threading.Thread(
            target=self._terminate_session,
            args=(session, self._auto_clean),
            daemon=True,
            name="InlineRetire",
        ).start()

    def cancel_inline(self) -> None:
        """Abort the running inline action. The warm standby stays untouched."""
        self._inline_callbacks.clear()
        self._inline_delta_callbacks.clear()
        with self._lock:
            session = self._sessions.pop(INLINE_RUN, None)
            codex_proc = self._codex_procs.pop("__inline_codex__", None)
        if codex_proc is not None:
            _kill_quietly(codex_proc)
        if session:
            self._terminate_session(session, auto_clean=self._auto_clean)

    def _terminate_session(self, session: PresetSession, auto_clean: bool) -> None:
        session.busy = False
        session.current_message_id = None
        cid = session.conversation_id
        for tmp_file in session.temp_files:
            try:
                if tmp_file.exists():
                    tmp_file.unlink()
            except Exception:
                pass
        session.temp_files.clear()
        try:
            if session.proc.stdin:
                session.proc.stdin.close()
        except Exception:
            pass
        try:
            if session.proc.poll() is None:
                session.proc.terminate()
                try:
                    session.proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    session.proc.kill()
        except Exception:
            pass
        if auto_clean and cid:
            clean_conversation_async(cid)

    def stop_generation(self, preset_id: str, auto_clean: bool = True) -> None:
        self._turn_log.stopped(preset_id)
        ev = self._api_cancel.get(preset_id)
        if ev:
            ev.set()
        with self._lock:
            self._api_busy.discard(preset_id)
            session = self._sessions.pop(preset_id, None)
            codex_proc = self._codex_procs.pop(preset_id, None)
        if codex_proc is not None:
            _kill_quietly(codex_proc)
        if session:
            self._terminate_session(session, auto_clean=auto_clean)

    def clear_session(self, preset_id: str, auto_clean: bool = True) -> None:
        self._api_histories.pop(preset_id, None)
        self._claude_histories.pop(preset_id, None)
        self._codex_histories.pop(preset_id, None)
        with self._lock:
            self._transcripts.pop(preset_id, None)
            self._last_engine.pop(preset_id, None)
        self.stop_generation(preset_id, auto_clean=auto_clean)

    def drop_last_turn(self, preset_id: str, auto_clean: bool = True) -> bool:
        """Forget the preset's newest finished exchange (the page is regenerating it).
        Only the history of the engine that answered it changes. For agy / Claude Code
        the process still remembers it, so it is ended: the next turn starts a new one
        and replays the shortened transcript."""
        engine = self._last_engine.get(preset_id)
        stores: dict[str, dict[str, list[Any]]] = {
            ENGINE_GEMINI_API: self._api_histories,
            ENGINE_CLAUDE_API: self._claude_histories,
            ENGINE_CODEX: self._codex_histories,
        }
        if engine in stores:
            return _pop_last_pair(stores[engine].get(preset_id) or [])
        stale: PresetSession | None = None
        with self._lock:
            if engine is None:
                # Restored conversation with no turn sent yet: every store holds it.
                for store in stores.values():
                    _pop_last_pair(store.get(preset_id) or [])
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
            self._api_histories[preset_id] = gemini
            self._claude_histories[preset_id] = claude
            self._codex_histories[preset_id] = list(plain)
            with self._lock:
                self._transcripts[preset_id] = list(plain)
        return len(pairs)

    def cleanup_all(self, auto_clean: bool = True) -> None:
        self._stop_reaper.set()
        for ev in self._api_cancel.values():
            ev.set()
        self._api_histories.clear()
        self._claude_histories.clear()
        self._codex_histories.clear()
        with self._lock:
            self._transcripts.clear()
            self._last_engine.clear()
            codex_procs = list(self._codex_procs.values())
            self._codex_procs.clear()
            self._api_busy.clear()
            self._dispatching.clear()
            sessions = list(self._sessions.values())
            self._sessions.clear()
        for proc in codex_procs:
            _kill_quietly(proc)
        for session in sessions:
            self._terminate_session(session, auto_clean=auto_clean)
