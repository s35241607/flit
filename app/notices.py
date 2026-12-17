"""Completion notices: whether a chat turn's end deserves a small card while the user is
in another program (DESIGN.md "Completion Notices").

Pure logic, no pywebview or WinForms: FlitApp feeds it the turns it starts and the
events it sends to the page, and draws what `decide` returns on the selection toolbar.
A notice names the preset and what happened, never the question or the reply.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from typing import Any

# A turn shorter than this ends before the user has really left: no card.
NOTICE_MIN_TURN_S = 3.0
# Turns remembered at most (a turn that never ends is dropped oldest first).
MAX_TRACKED = 50

DONE = "done"
ERROR = "error"
APPROVAL = "approval"

_MESSAGES = {
    DONE: "回覆好了",
    ERROR: "回覆失敗",
    APPROVAL: "等待你允許",
}


@dataclass(frozen=True)
class Notice:
    preset_id: str
    kind: str  # DONE | ERROR | APPROVAL
    text: str


def notice_text(preset_name: str, kind: str) -> str:
    """「閒聊」回覆好了: the preset's own name (cut when long) and what happened."""
    name = " ".join(str(preset_name or "").split())
    if len(name) > 16:
        name = name[:15] + "…"
    message = _MESSAGES.get(kind, _MESSAGES[DONE])
    return f"「{name}」{message}" if name else message


class NoticeTracker:
    """Remembers when each chat turn started (by message id) until it ends."""

    def __init__(self) -> None:
        self._turns: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def turn_started(self, preset_id: str, message_id: str, t: float) -> None:
        if not preset_id or not message_id:
            return
        with self._lock:
            if len(self._turns) >= MAX_TRACKED:
                self._turns.pop(next(iter(self._turns)))
            self._turns[message_id] = (preset_id, t)

    def turn_stopped(self, preset_id: str) -> None:
        """Stop or clear: the preset's turns end without a notice."""
        with self._lock:
            for mid in [m for m, (p, _) in self._turns.items() if p == preset_id]:
                del self._turns[mid]

    def decide(
        self,
        event: dict[str, Any],
        now: float,
        *,
        flit_in_front: bool,
        enabled: bool,
        quiet: bool,
        preset_name: str = "",
    ) -> Notice | None:
        """The notice an event to the page calls for, if any. Ends the turn on done /
        error (whether or not a card is shown); an approval leaves it running."""
        kind = event.get("type")
        if kind not in ("done", "error", "interrupt"):
            return None
        message_id = str(event.get("messageId") or "")
        preset_id = str(event.get("presetId") or "")
        with self._lock:
            turn = self._turns.get(message_id)
            if turn is None or turn[0] != preset_id:
                return None  # not a chat turn Flit started (the toolbar's), or stopped
            if kind != "interrupt":
                del self._turns[message_id]
        started = turn[1]
        if flit_in_front or not enabled or quiet:
            return None
        if kind == "interrupt":
            notice_kind = APPROVAL
        else:
            if now - started < NOTICE_MIN_TURN_S:
                return None
            notice_kind = DONE if kind == "done" else ERROR
        return Notice(preset_id, notice_kind, notice_text(preset_name, notice_kind))
