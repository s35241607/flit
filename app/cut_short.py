"""Replies an API ended before they were complete: which stop reasons mean that, as one
of a few kinds the page (utils/incomplete.ts), the history and the toolbar know.

Sources (checked 2026-12): platform.claude.com "Stop reasons and fallback" and
ai.google.dev "generateContent" (FinishReason). A value neither list has counts as
"other": a reply marked by mistake is better than a cut one shown as complete."""

from __future__ import annotations

# kind -> why, in a few words (the toolbar's card has little room)
CUT_KINDS = {
    "length": "已達長度上限",
    "context": "對話太長",
    "safety": "被安全機制擋下",
    "recitation": "和現有內容太像",
    "ended": "連線中途結束",
    "other": "模型提早停止",
}

_CLAUDE = {
    "end_turn": "",
    "stop_sequence": "",
    "max_tokens": "length",
    "model_context_window_exceeded": "context",
    "refusal": "safety",
    "server_timeout": "ended",
}

_GEMINI = {
    "STOP": "",
    "MAX_TOKENS": "length",
    "CONTINUATION": "length",
    "SAFETY": "safety",
    "PROHIBITED_CONTENT": "safety",
    "BLOCKLIST": "safety",
    "SPII": "safety",
    "ESCALATION": "safety",
    "RECITATION": "recitation",
}


def _kind(known: dict[str, str], reason: object) -> str:
    # Both APIs leave the reason empty until the model has stopped.
    return known.get(str(reason), "other") if reason else "ended"


def claude_cut(stop_reason: object) -> str:
    """"" for a complete reply, else its kind."""
    return _kind(_CLAUDE, stop_reason)


def gemini_cut(finish_reason: object, block_reason: object = "") -> str:
    """"" for a complete reply, else its kind. `block_reason`: promptFeedback's."""
    return "safety" if block_reason else _kind(_GEMINI, finish_reason)


def cut_note(kind: str) -> str:
    """What the toolbar says beside a result that is not whole."""
    return f"結果不完整：{CUT_KINDS.get(kind, CUT_KINDS['other'])}"
