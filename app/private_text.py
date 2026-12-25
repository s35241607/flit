"""Finds text in a picture that looks private (screen_capture.py, 遮住個資): phone numbers,
email addresses, card and Taiwan ID numbers, keys and tokens, in the words Windows' OCR
read. Plain rules on this machine; nothing is sent, kept or logged.

It can miss some: the OCR misreads characters, and a name or an address has no shape to
look for. So the panel says what was found, never that nothing is left (SECURITY.md 9).
When in doubt a match counts: covering too much is undone with one key."""

from __future__ import annotations

import re
import unicodedata

from screen_text import WORD_GAP, Line

Box = tuple[float, float, float, float]

_SEP = r"[-. ]?"
# On the text with letters the OCR takes for digits turned back (_digits).
_NUMBERS = (
    r"(?<!\d)09\d{2}" + _SEP + r"\d{3}" + _SEP + r"\d{3}(?!\d)",  # Taiwan mobile
    r"(?<![\d.])\(?0\d{1,3}(?:\) ?|[- ])\d{3,4}[- ]?\d{3,4}(?![\d.])",  # Taiwan landline
    r"(?:\+|\+ (?=886))\d{1,3}[-. ]?(?:\(?\d{1,4}\)?[-. ]?){1,5}\d{2,4}(?!\d)",  # with a country code
    r"(?<![\d.])(?:\(\d{3}\) ?|\d{3}[-. ])\d{3}[-. ]\d{4}(?![\d.])",  # North America
    r"(?<!\d)\d{4}([- ])\d{4}\1\d{4}\1\d{4}(?!\d)",  # a card in groups of four
    r"(?<!\d)3[47]\d{2}([- ])\d{6}\1\d{5}(?!\d)",  # American Express
)
# A number after its label counts also when its separators were read as something else.
_CALL = re.compile(
    r"(?:電話|手機|行動|聯絡|傳真|\b(?:tel|phone|mobile|cell|fax))(?:號碼|是|為)?[\s:]{0,3}([\d(+][\d ()+.一孓子-]{5,20}\d)", re.IGNORECASE
)
_CARD_RUN = re.compile(r"(?<![\d.])\d{13,19}(?![\d.])")
_ID = re.compile(r"(?<![A-Za-z0-9])[A-Z][1289]\d{8}(?!\d)")
_REST = r"(?: \d\w{5,})?"  # the OCR puts a space before a 1 in the middle of a key
_TEXTS = (
    r"[\w.+-]+ ?@ ?[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}",  # email
    r"\b[sprk]k[-_][\w-]{8,}" + _REST,  # OpenAI, Anthropic, Stripe
    r"\bgh[pousr][-_][^\s,;，；。]{10,}" + _REST, r"\bgithub_pat_\w{16,}", r"\bglpat-[\w-]{12,}",
    r"\bA[KS]IA[0-9A-Z]{12,}", r"\bAIza[\w-]{20,}", r"\bxox[a-z]-[\w-]{8,}",
    r"\beyJ[\w-]{8,}(?:\.[\w-]+)*",  # JWT
    r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
)
_NUMBER_RES = tuple(re.compile(p) for p in _NUMBERS)
_TEXT_RES = tuple(re.compile(p, re.ASCII) for p in _TEXTS)
# "password: ..." - only what follows the label is private.
_LABELLED = re.compile(
    r"(?:pass(?:word|wd|code)|pwd|secret|token|api[ _-]?key|access[ _-]?key|bearer|密碼|金鑰|權杖)"
    r"(?:\s*(?:[:=]|是|為)\s*|(?<=bearer) )[\"']?([^\s\"',;，；。]{4,}(?: \d\w{2,})?)",
    re.IGNORECASE,
)
_LONG = re.compile(r"(?<![\w/\\.-])[A-Za-z0-9_-]{24,}(?![\w/\\.])", re.ASCII)
# As the OCR misreads digits: an O, a slashed zero of a code font (ø, e), a 1.
_LIKE_DIGITS = str.maketrans({**dict.fromkeys("OoQDeøØ", "0"), **dict.fromkeys("lI|", "1")})
# In a line with Chinese it reads "0912-345-678" as "0912一345一678".
_DASH_READ_AS_ONE = re.compile(r"(?<=[0-9A-Za-z)])( ?)一(?=\1[0-9A-Za-z(])")


def _plain(text: str) -> str:
    """Full-width forms and every kind of dash as ASCII, one character for one."""
    out = []
    for ch in text:
        flat = unicodedata.normalize("NFKC", ch)
        flat = flat if len(flat) == 1 else ch
        out.append("-" if flat in "‐‑‒–—―−·" else flat)
    return _DASH_READ_AS_ONE.sub(r"\1-", "".join(out))


def _luhn(digits: str) -> bool:
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _spans(text: str) -> list[tuple[int, int]]:
    digits = text.translate(_LIKE_DIGITS)
    spans = [m.span() for r in _NUMBER_RES for m in r.finditer(digits)]
    spans += [m.span() for m in _CARD_RUN.finditer(digits) if _luhn(m.group())]
    spans += [m.span() for r in (_ID, *_TEXT_RES) for m in r.finditer(text)]
    spans += [m.span(1) for m in _CALL.finditer(text) if sum(ch.isdigit() for ch in m.group(1)) >= 7]
    spans += [m.span(1) for m in _LABELLED.finditer(text)]
    for m in _LONG.finditer(text):  # a key of no known kind: long, and all kinds of characters
        if all(re.search(kind, m.group()) for kind in ("[a-z]", "[A-Z]", "[0-9]")):
            spans.append(m.span())
    return spans


def find_private(lines: list[Line]) -> list[list[Box]]:
    """For each thing found, the boxes of its words. Two finds that share a word are one."""
    out: list[list[Box]] = []
    for line in lines:
        text, owner = "", []  # owner: the word each character came from
        near = WORD_GAP * max((r[3] - r[1] for _w, r in line), default=0.0)
        for i, (word, r) in enumerate(line):
            if i and abs(r[0] - line[i - 1][1][2]) >= near:  # as screen_text.join_words
                text += " "
                owner.append(-1)
            text += word
            owner += [i] * len(word)
        groups: list[set[int]] = []
        for a, b in _spans(_plain(text)):
            words = set(owner[a:b]) - {-1}
            for other in [g for g in groups if g & words]:
                words |= other
                groups.remove(other)
            if words:
                groups.append(words)
        out += [[line[i][1] for i in sorted(g)] for g in sorted(groups, key=min)]
    return out
