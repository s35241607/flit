"""Text of a selection-toolbar result: the model's answer cleaned for the card, both
while it streams and once it is done.

The translate action asks for [MAIN]...[/MAIN] or [ITEM]...[/ITEM] around the
translation; only what is inside is kept (pasted back, copied, shown). A streamed
answer is cleaned the same way as far as it has arrived, so the card only ever grows
into the final text: no tags flash by and nothing disappears when the answer ends.
"""

from __future__ import annotations

import re

_MAIN = re.compile(r"\[MAIN[^\]]*\](.*?)\[/MAIN\]", re.DOTALL | re.IGNORECASE)
_ITEM = re.compile(r"\[ITEM[^\]]*\](.*?)\[/ITEM\]", re.DOTALL | re.IGNORECASE)
_FENCE = re.compile(r"^```[a-zA-Z0-9_-]*\s*\n(.*?)\n```\s*$", re.DOTALL)

_OPEN = {"MAIN": re.compile(r"\[MAIN[^\]]*\]", re.IGNORECASE), "ITEM": re.compile(r"\[ITEM[^\]]*\]", re.IGNORECASE)}
# A tag cut off at the end of what has arrived so far: "[", "[MA", "[ITEM lang=zh", "[/MA"...
_OPEN_TAIL = re.compile(r"\[(?:M(?:A(?:I(?:N[^\]]*)?)?)?|I(?:T(?:E(?:M[^\]]*)?)?)?)?$", re.IGNORECASE)
_CLOSE_TAIL = re.compile(r"\[(?:/(?:M(?:A(?:I(?:N)?)?)?|I(?:T(?:E(?:M)?)?)?)?)?$", re.IGNORECASE)


def clean_result(raw: str) -> str:
    """The finished answer as the card shows it and paste-back inserts it: the
    [MAIN] (else [ITEM]) content, or the body of a fully fenced answer, or the text."""
    text = (raw or "").strip()
    if not text:
        return ""
    for pair in (_MAIN, _ITEM):
        m = pair.search(text)
        if m:
            return m.group(1).strip()
    m = _FENCE.match(text)
    if m:
        return m.group(1).strip()
    return text


def preview_result(partial: str) -> str:
    """What to show of an answer still streaming: the part clean_result() will keep,
    as far as it has arrived ("" while only the start of a tag is there)."""
    text = (partial or "").strip()
    if not text:
        return ""
    for name, pair in (("MAIN", _MAIN), ("ITEM", _ITEM)):
        m = pair.search(text)
        if m:
            return m.group(1).strip()
        opened = _OPEN[name].search(text)
        if opened:
            body = text[opened.end():]
            return _CLOSE_TAIL.sub("", body).strip()
    if "```".startswith(text):
        return ""  # maybe the start of a fence
    if text.startswith("```"):
        if "\n" not in text:
            return ""
        body = text.split("\n", 1)[1]
        return re.sub(r"\n?`{1,3}$", "", body).strip()
    return _OPEN_TAIL.sub("", text).strip()
