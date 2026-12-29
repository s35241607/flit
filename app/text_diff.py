"""What a rewrite changed (改寫對照): the original and the new text as pieces that stayed
and pieces that changed, each of which can be turned back. Pure logic: the toolbar
(selection_tooltip.py) measures and draws."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from difflib import SequenceMatcher

# A word or number, a run of blanks, a line end, else one character (Chinese, punctuation).
_TOKEN = re.compile(r"\n|[^\S\n]+|[A-Za-z0-9\u00c0-\u024f]+(?:['’][A-Za-z]+)*|[\s\S]")
_BLANK = re.compile(r"[^\S\n]+")
_PUNCTUATION = re.compile(r"[^\w\s]")
# Never at the start of a line, nor alone at the end of one.
_CLOSING = set("，。、；：？！）」』】》〉”’…,.;:?!)]}%")
_OPENING = set("（「『【《〈“‘([{")
MAX_TOKENS = 4000  # comparing takes time with the square of it
MIN_KEPT = 0.25  # less of the text kept: a new text, not a corrected one


@dataclass
class Piece:
    """Text that stayed (`old` == `new`), or a change; `off`: turned back to the original."""

    old: str
    new: str
    changed: bool = False
    off: bool = False


@dataclass
class TextDiff:
    pieces: list[Piece] = field(default_factory=list)
    # So much is new that marking it would say nothing: only the new text is shown.
    rewritten: bool = False

    @property
    def changes(self) -> list[int]:
        return [i for i, p in enumerate(self.pieces) if p.changed]

    def toggle(self, index: int) -> None:
        self.pieces[index].off = not self.pieces[index].off

    def text(self) -> str:
        """What takes the original's place."""
        return "".join(p.old if p.off else p.new for p in self.pieces)

    def summary(self) -> str:
        if self.rewritten:
            return "改動很大，只顯示新的文字"
        on = [self.pieces[i].off for i in self.changes].count(False)
        return f"採用 {on} / {len(self.changes)} 處修改"


def _keeps_apart(tokens: list[str]) -> bool:
    """Kept text long enough to part two changes: more than blanks, punctuation or a lone
    Chinese character, which would leave crumbs between the marks."""
    words = [t for t in tokens if t.strip() and not _PUNCTUATION.fullmatch(t)]
    return "\n" in tokens or len(words) > 1 or (len(words) == 1 and words[0].isascii())


def compare(original: str, result: str) -> TextDiff:
    old, new = (t.replace("\r\n", "\n").replace("\r", "\n") for t in (original, result))
    a, b = _TOKEN.findall(old), _TOKEN.findall(new)
    if len(a) > MAX_TOKENS or len(b) > MAX_TOKENS:
        return TextDiff([Piece(new, new)], rewritten=True)
    kept = 0
    pieces: list[Piece] = []
    blocks = SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    for n, (tag, a0, a1, b0, b1) in enumerate(blocks):
        was, now = "".join(a[a0:a1]), "".join(b[b0:b1])
        if tag == "equal":
            kept += len(was.replace(" ", ""))
            if not 0 < n < len(blocks) - 1 or _keeps_apart(a[a0:a1]):
                pieces.append(Piece(was, was))
                continue
        if pieces and pieces[-1].changed:
            pieces[-1].old += was
            pieces[-1].new += now
        else:
            pieces.append(Piece(was, now, changed=True))
    whole = max(len(old.replace(" ", "")), len(new.replace(" ", "")), 1)
    if old != new and kept / whole < MIN_KEPT:
        return TextDiff([Piece(new, new)], rewritten=True)
    return TextDiff(pieces)


def _wrap_units(text: str) -> list[str]:
    """Where a line may break: after a word and its blanks, around a Chinese character;
    punctuation stays with what it belongs to."""
    units: list[str] = []
    glue = False  # the next token belongs to the last unit
    for token in _TOKEN.findall(text):
        if token == "\n":
            units.append(token)
            glue = False
        elif units and units[-1] != "\n" and (glue or token in _CLOSING or _BLANK.fullmatch(token)):
            units[-1] += token
            glue = token in _OPENING
        else:
            units.append(token)
            glue = token in _OPENING
    return units


@dataclass
class Run:
    """Words on one line that look the same. `state`: "same", "old" or "new"; `piece`: the
    change it belongs to, -1 for text that stayed."""

    x: int
    line: int
    w: int
    text: str
    state: str
    piece: int


def lay_out(diff: TextDiff, measure: Callable[[str], int], width: int, gap: int = 0) -> tuple[list[Run], int]:
    """The pieces in lines of `width`, and how many lines. Both sides of a change are always
    there, so turning one back moves nothing."""
    runs: list[Run] = []
    x = line = 0

    def put(text: str, state: str, piece: int) -> None:
        nonlocal x, line
        for unit in _wrap_units(text):
            if unit == "\n":
                if state == "old":  # a line end that is gone: shown, it breaks nothing
                    unit = "↵"
                else:
                    x, line = 0, line + 1
                    continue
            rest = unit
            while rest:
                part = rest
                w = measure(part)
                if x and x + measure(part.rstrip()) > width:
                    x, line = 0, line + 1
                    continue
                if w > width and len(part.rstrip()) > 1 and measure(part.rstrip()) > width:
                    # A word longer than a line (an address): cut where it is full.
                    low, high = 1, len(part)
                    while low < high:
                        mid = (low + high + 1) // 2
                        low, high = (mid, high) if measure(part[:mid]) <= width else (low, mid - 1)
                    part = part[:low]
                    w = measure(part)
                last = runs[-1] if runs else None
                if last and (last.line, last.state, last.piece) == (line, state, piece) and last.x + last.w == x:
                    last.text += part
                    last.w += w
                else:
                    runs.append(Run(x, line, w, part, state, piece))
                x += w
                rest = rest[len(part):]

    for i, piece in enumerate(diff.pieces):
        if not piece.changed:
            put(piece.new, "same", -1)
            continue
        put(piece.old, "old", i)
        if piece.old and piece.new and x:
            x += gap
        put(piece.new, "new", i)
        if x:
            x += gap
    return runs, line + 1
