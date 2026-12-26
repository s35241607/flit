"""Drawing along the words of a boxed picture (screen_capture.py): a highlighter follows
them like a text selection, a box, mosaic or spotlight grows until it cuts through none. Pure
functions on the lines the OCR read: [[(word, (left, top, right, bottom)), ...], ...]."""

from __future__ import annotations

from typing import Any

from capture_look import _wide

Rect = tuple[int, int, int, int]
Point = tuple[int, int]

TOOLS = ("rect", "marker", "mosaic", "spotlight")
TOUCH = 0.3  # of a word's width and height under a box: less only brushes it


def pieces(line: list[Any]) -> list[Any]:
    """The words of a line, Chinese ones cut into characters: a reading may have a whole
    sentence as one word."""
    out: list[Any] = []
    for text, (left, top, right, bottom) in line:
        if len(text) > 1 and all(_wide(ch) for ch in text):
            step = (right - left) / len(text)
            out += [(ch, (left + i * step, top, left + (i + 1) * step, bottom)) for i, ch in enumerate(text)]
        else:
            out.append((text, (left, top, right, bottom)))
    return out


def _around(rects: list[Any]) -> Rect:
    return (
        int(min(r[0] for r in rects)), int(min(r[1] for r in rects)),
        int(max(r[2] for r in rects) + 0.999), int(max(r[3] for r in rects) + 0.999),
    )


def _find(lines: list[list[Any]], p: Point, reach: float) -> tuple[int, int] | None:
    """(line, word) under `p`; the space between two words of a line belongs to the nearer."""
    for i, line in enumerate(lines):
        if not line:
            continue
        left, top, right, bottom = _around([r for _w, r in line])
        if left - reach <= p[0] <= right + reach and top - reach <= p[1] <= bottom + reach:
            k = min(range(len(line)), key=lambda n: _away(line[n][1], p[0]))
            r = line[k][1]
            if _away(r, p[0]) <= max(reach, 0.6 * (r[3] - r[1])):
                return i, k
    return None


def _away(r: Any, x: float) -> float:
    return max(r[0] - x, x - r[2], 0.0)


def word_at(lines: list[Any], p: Point, reach: float) -> Rect | None:
    """The word a click takes: one word, or a run of Chinese up to its punctuation."""
    cut = [pieces(line) for line in lines]
    found = _find(cut, p, reach)
    if found is None:
        return None
    line, k = cut[found[0]], found[1]

    def joined(a: int, b: int) -> bool:
        (s, r), (t, q) = line[a], line[b]
        chinese = all(_wide(ch) and ch.isalnum() for ch in s + t)
        return chinese and q[0] - r[2] < 0.6 * (r[3] - r[1])

    first = last = k
    while first > 0 and joined(first - 1, first):
        first -= 1
    while last + 1 < len(line) and joined(last, last + 1):
        last += 1
    return _on_line(line, line[first:last + 1])


def selected(lines: list[Any], start: Point, end: Point, reach: float) -> list[Rect]:
    """What a drag from a word to `end` selects, a rect for each line, as in a text. Empty
    when it did not begin on a word."""
    cut = [line for line in (pieces(line) for line in lines) if line]
    first = _find(cut, start, reach)
    if first is None:
        return []

    def far(i: int) -> tuple[float, float]:
        left, top, right, bottom = _around([r for _w, r in cut[i]])
        return max(top - end[1], end[1] - bottom, 0.0), max(left - end[0], end[0] - right, 0.0)

    i = min(range(len(cut)), key=far)
    last = i, min(range(len(cut[i])), key=lambda n: _away(cut[i][n][1], end[0]))
    (i0, k0), (i1, k1) = sorted((first, last))
    out = []
    for i in range(i0, i1 + 1):
        words = cut[i][k0 if i == i0 else 0:k1 + 1 if i == i1 else None]
        out.append(_on_line(cut[i], words))
    return out


def _on_line(line: list[Any], words: list[Any]) -> Rect:
    """Around some words of a line, as high as the whole line: `a` is lower than `gh`."""
    a, b = _around([r for _w, r in words]), _around([r for _w, r in line])
    return a[0], b[1], a[2], b[3]


def strokes(rects: list[Rect], pad: float, box: Rect) -> tuple[float, list[Point]]:
    """(width, points) of the highlighter that covers these parts of lines. Lines close
    together get a thinner one: two washes over each other would show as a dark band."""
    middles = [(r[1] + r[3]) / 2 for r in rects]
    width = max(r[3] - r[1] for r in rects) + 2 * pad
    steps = [abs(b - a) for a, b in zip(middles, middles[1:]) if abs(b - a) >= 4]
    points: list[Point] = []
    for r, y in zip(rects, middles):
        points += [(max(box[0], int(r[0] - pad)), round(y)), (min(box[2], int(r[2] + pad)), round(y))]
    return min([width, *steps]), points


def tallest(lines: list[Any], box: Rect) -> float:
    """The height of the largest words in `box`."""
    return max((
        r[3] - r[1] for line in lines for _w, r in line
        if r[0] < box[2] and r[2] > box[0] and r[1] < box[3] and r[3] > box[1]
    ), default=0.0)


def grown(lines: list[Any], box: Rect, pad: float) -> Rect:
    """`box`, larger where its edge went through a word. Never smaller: mosaic always covers
    all that was drawn, also where no word was recognised."""
    left, top, right, bottom = box
    touched = []
    for line in lines:
        for _w, r in pieces(line):
            w, h = min(r[2], right) - max(r[0], left), min(r[3], bottom) - max(r[1], top)
            # A drag along one line is lower than the line: its middle counts as well.
            across = h >= TOUCH * (r[3] - r[1]) or (h >= 0 and top <= (r[1] + r[3]) / 2 <= bottom) or (
                h >= 0 and r[1] <= top and bottom <= r[3]
            )
            if across and w >= min(TOUCH * (r[2] - r[0]), TOUCH * (right - left)) and w > 0:
                touched.append((r[0] - pad, r[1] - pad, r[2] + pad, r[3] + pad))
    return _around([box, *touched])
