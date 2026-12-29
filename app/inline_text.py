"""Text of a selection-toolbar result: the model's answer cleaned for the card, both
while it streams and once it is done.

The translate action asks for [MAIN]...[/MAIN] or [ITEM]...[/ITEM] around the
translation; only what is inside is kept (pasted back, copied, shown). A streamed
answer is cleaned the same way as far as it has arrived, so the card only ever grows
into the final text: no tags flash by and nothing disappears when the answer ends.
"""

from __future__ import annotations

import re

def _open_tag(name: str) -> str:
    """An opening tag: at the start of a line (any case, attributes or not), with lang=,
    or in capitals as the prompts write it. `[main]`, `[Maintenance]` or `[Items]` in
    the middle of a sentence is ordinary text."""
    any_case = f"(?i:{name})"
    return (
        rf"(?:(?:^|\n)[ \t]*\[{any_case}(?:\s+[^\]]*)?\]"
        rf"|\[{any_case}\s+lang=[^\]]+\]"
        rf"|\[{name}\])"
    )


_MAIN = re.compile(_open_tag("MAIN") + r"(.*?)\[/(?i:MAIN)\]", re.DOTALL)
_ITEM = re.compile(_open_tag("ITEM") + r"(.*?)\[/(?i:ITEM)\]", re.DOTALL)
_FENCE = re.compile(r"^```[^\r\n`]*\r?\n(.*?)\r?\n```\s*$", re.DOTALL)
_FENCE_CLOSED_MID = re.compile(r"^```[^\r\n`]*\r?\n.*?\r?\n```[ \t]*\r?\n\s*\S", re.DOTALL)

_OPEN = {"MAIN": re.compile(_open_tag("MAIN")), "ITEM": re.compile(_open_tag("ITEM"))}
# A tag cut off at the end of what has arrived so far: "[", "[MA", "[ITEM lang=zh"...
# In any case at the start of a line, in capitals anywhere (as _open_tag reads them).
_TAIL_NAME = r"(?:M(?:A(?:I(?:N(?:\s[^\]]*)?)?)?)?|I(?:T(?:E(?:M(?:\s[^\]]*)?)?)?)?)?"
_OPEN_TAIL = re.compile(rf"(?:(?:^|\n)[ \t]*\[(?i:{_TAIL_NAME})|\[{_TAIL_NAME})$")
_CLOSE_TAIL = re.compile(r"\[(?:/(?:M(?:A(?:I(?:N)?)?)?|I(?:T(?:E(?:M)?)?)?)?)?$", re.IGNORECASE)


_ORIG = re.compile(r"\[ORIG\](.*?)(?:\[/ORIG\]|$)", re.DOTALL)
_ORIG_TAIL = re.compile(r"\[(?:O(?:R(?:I(?:G)?)?)?)?$")


def split_picture_answer(raw: str, done: bool) -> tuple[str, str]:
    """(translation, original text) of an answer about a boxed part of the screen:
    [MAIN]translation[/MAIN] and [ORIG]text in the picture[/ORIG], in either order. While
    it streams (`done` False) the original stays "" until it is complete."""
    text = raw or ""
    found = _ORIG.search(text)
    orig = ""
    if found:
        if done or found.group(0).endswith("[/ORIG]"):
            orig = found.group(1).strip()
        text = text[: found.start()] + text[found.end():]
    elif not done:
        text = _ORIG_TAIL.sub("", text)
    return (clean_result(text) if done else preview_result(text)), orig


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
    # The model now and then leaves the closing tag out: the tag must not be pasted.
    for opening in _OPEN.values():
        m = opening.match(text)
        if m:
            return text[m.end():].strip()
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
        # If text already continues after a closing fence, this is not a fully-fenced
        # reply and clean_result() will keep the raw text intact.
        if _FENCE_CLOSED_MID.match(text):
            return text
        if "\n" not in text:
            return ""
        body = text.split("\n", 1)[1]
        return re.sub(r"\r?\n?`{1,3}$", "", body).strip()
    return _OPEN_TAIL.sub("", text).strip()
