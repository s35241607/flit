"""Reads the text in pictures with PP-OCRv6 (see fine_text.py), in a process of its own:
what the models need (150 MB and more) is gone when it ends, and a crash in native code
takes nothing else with it.

Usage: python -I fine_text_worker.py <folder with lib, det.onnx, rec.onnx, rec.yml> [larger rec model]

stdin: for each picture a header (`HEAD`: width, height) and its RGB bytes. stdout: a line
of ASCII JSON first ({"ready": true}) and one for each picture, {"lines": [[[word, [left,
top, right, bottom]], ...], ...]} (null: too much text) or {"error": "..."}. It ends when stdin closes. Nothing is
logged or written to disk, and nothing goes to the network.
"""

from __future__ import annotations

import json
import math
import os
import re
import struct
import sys
import time
from typing import Any

# Before onnxruntime loads: its official builds report usage to Microsoft unless told not
# to (the Windows wheel through Windows' event tracing, others over HTTPS). load() turns off
# the rest. One thread for numpy's own maths: it would reserve 400 MB for more.
os.environ["ORT_DISABLE_TELEMETRY"] = "1"
os.environ["OPENBLAS_NUM_THREADS"] = "1"

HEAD = struct.Struct("<II")
THREADS = max(1, min(4, (os.cpu_count() or 2) // 2))
DET_AREA = 1_000_000  # pixels at most: a larger picture is made smaller to find its lines
REC_LENGTH = 200_000  # pixels of text (its lines REC_HEIGHT high) at most: a full 4K screen has 150 000
READ_BUDGET_S = 9.0  # a page a slow computer would need longer for is given up early
DET_INK, DET_SURE, DET_GROW = 0.2, 0.45, 1.4  # the model's own settings (its inference.yml)
REC_HEIGHT = 48
REC_SIDE = 3200
REC_SURE = 0.5  # what it is less sure of is an icon, mostly
CAREFUL_SURE = 0.98  # lines the model is less sure of are read again by the larger one, if there is one
CAREFUL_BUDGET_S = 4.0  # for all of them, the least sure first (0.4 s a line)
SPACE = 0.11  # of the line's height, on either side of a space between two words
WIDE = re.compile(r"[\u2e80-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uf900-\ufaff\uff00-\uffef]")

Box = tuple[float, float, float, float]


def read_characters(text: str) -> list[str]:
    """The characters the model knows, from its inference.yml: the list under
    `character_dict`, as YAML writes single characters."""
    out: list[str] = []
    for row in text.split("  character_dict:\n", 1)[1].split("\n"):
        if not row.startswith("  - "):
            break
        value = row[4:]
        if len(value) > 1 and value[0] == value[-1] == "'":
            value = value[1:-1].replace("''", "'")
        elif len(value) > 1 and value[0] == value[-1] == '"':
            value = re.sub(
                r"\\(?:x([0-9A-Fa-f]{2})|u([0-9A-Fa-f]{4})|U([0-9A-Fa-f]{8})|(.))",
                lambda m: chr(int(m[1] or m[2] or m[3], 16)) if m[4] is None
                else {"N": "\x85", "_": "\xa0", "L": "\u2028", "P": "\u2029", "t": "\t", "0": "\0", "e": "\x1b"}.get(m[4], m[4]),
                value[1:-1],
            )
        out.append(value)
    return out


def too_slow(read: float, length: float, seconds: float) -> bool:
    """`read` of `length` pixels of text took `seconds`: will the rest take too long? Not
    asked before a tenth is read, or the first line alone would decide."""
    return read >= 0.1 * length and seconds * length > READ_BUDGET_S * read


def split_words(chars: list[tuple[str, float]], length: float, height: float) -> list[tuple[str, float, float]]:
    """(word, start, end) along a line `length` long, from its characters and where the
    middle of each is. A Chinese or Japanese character is a word of its own, as in
    Windows' readings; words with a space between them are SPACE apart on either side of
    it, others touch (screen_text.join_words goes by that)."""
    out: list[tuple[str, float, float]] = []
    start, joined = 0.0, False
    for i, (ch, at) in enumerate(chars):
        after = chars[i + 1][1] if i + 1 < len(chars) else None
        if ch.isspace():
            start, joined = min(at + SPACE * height, after if after is not None else length), False
            continue
        if after is None:
            end = length
        elif chars[i + 1][0].isspace():
            end = max(at, after - SPACE * height)
        else:
            end = (at + after) / 2
        end = max(end, start)
        if joined and out and not WIDE.match(ch) and not WIDE.match(out[-1][0][-1]):
            out[-1] = (out[-1][0] + ch, out[-1][1], end)
        else:
            out.append((ch, start, end))
        start, joined = end, True
    return out


def part_neighbours(boxes: list[Box]) -> list[Box]:
    """The room around two pieces of one line may overlap: each gets half of it, or they
    would count as two lines (screen_text.reading_order)."""
    out = sorted(boxes)
    for i in range(len(out)):
        for j in range(i + 1, len(out)):
            a, b = out[i], out[j]
            if b[0] >= a[2]:
                break
            low = min(a[3] - a[1], b[3] - b[1])
            if min(a[3], b[3]) - max(a[1], b[1]) >= 0.5 * low and a[2] < b[2] and a[2] - b[0] < low:
                middle = (a[2] + b[0]) / 2
                out[i], out[j] = (a[0], a[1], middle, a[3]), (middle, b[1], b[2], b[3])
    return out


def find_blobs(ink: Any, sure: Any, np: Any) -> list[tuple[int, int, int, int, float]]:
    """(left, top, right, bottom, mean of `sure`) of each connected piece of `ink`."""
    parent: list[int] = []

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    runs: list[tuple[int, int, int]] = []
    above: list[tuple[int, int, int]] = []
    edges = np.diff(np.pad(ink.astype(np.int8), ((0, 0), (1, 1))), axis=1)
    for y in range(ink.shape[0]):
        cuts = np.flatnonzero(edges[y]).tolist()
        row: list[tuple[int, int, int]] = []
        first = 0
        for a, b in zip(cuts[::2], cuts[1::2]):
            i = len(parent)
            parent.append(i)
            runs.append((y, a, b))
            row.append((a, b, i))
            while first < len(above) and above[first][1] < a:
                first += 1
            k = first
            while k < len(above) and above[k][0] <= b:
                parent[find(above[k][2])] = find(i)
                k += 1
        above = row
    blobs: dict[int, list[float]] = {}
    for i, (y, a, b) in enumerate(runs):
        blob = blobs.setdefault(find(i), [a, y, b, y + 1, 0.0, 0])
        blob[0], blob[1] = min(blob[0], a), min(blob[1], y)
        blob[2], blob[3] = max(blob[2], b), max(blob[3], y + 1)
        blob[4] += float(sure[y, a:b].sum())
        blob[5] += b - a
    return [(int(l), int(t), int(r), int(b), s / n) for l, t, r, b, s, n in blobs.values()]


class Reader:
    def __init__(self, folder: str, careful: str = "") -> None:
        sys.path.insert(0, os.path.join(folder, "lib"))
        import numpy as np
        import onnxruntime as ort  # type: ignore
        from PIL import Image

        ort.disable_telemetry_events()
        ort.set_default_logger_severity(4)
        self.np, self.Image = np, Image

        def session(name: str) -> Any:
            options = ort.SessionOptions()
            options.intra_op_num_threads, options.inter_op_num_threads = THREADS, 1
            options.add_session_config_entry("session.intra_op.allow_spinning", "0")  # idle threads sleep
            return ort.InferenceSession(os.path.join(folder, name), options, providers=["CPUExecutionProvider"])

        self.det, self.rec = session("det.onnx"), session("rec.onnx")
        # The same characters in the same order as `rec`: rec.yml is for both.
        self.careful = session(careful) if careful else None
        self.det_in, self.rec_in = self.det.get_inputs()[0].name, self.rec.get_inputs()[0].name
        with open(os.path.join(folder, "rec.yml"), encoding="utf-8", newline="\n") as f:
            self.chars = ["", *read_characters(f.read()), " "]
        self.mean = np.array([0.485, 0.456, 0.406], np.float32)
        self.spread = np.array([0.229, 0.224, 0.225], np.float32)

    def find(self, image: Any) -> list[Box]:
        """Where the lines of text are."""
        np = self.np
        w, h = image.size
        scale = min(1.0, math.sqrt(DET_AREA / (w * h)))
        wide, high = (max(32, round(side * scale / 32) * 32) for side in (w, h))
        pixels = np.asarray(image.resize((wide, high), self.Image.Resampling.BILINEAR), np.float32)[:, :, ::-1] / 255
        sure = self.det.run(None, {self.det_in: ((pixels - self.mean) / self.spread).transpose(2, 0, 1)[None]})[0][0, 0]
        out: list[Box] = []
        for left, top, right, bottom, mean in find_blobs(sure > DET_INK, sure, np):
            bw, bh = right - left, bottom - top
            if min(bw, bh) < 3 or mean < DET_SURE:
                continue
            # The model marks the core of a line: this much is around it.
            pad = bw * bh * DET_GROW / (2 * (bw + bh))
            out.append((
                max(0.0, (left - pad) * w / wide), max(0.0, (top - pad) * h / high),
                min(float(w), (right + pad) * w / wide), min(float(h), (bottom + pad) * h / high),
            ))
        return part_neighbours(out)

    def recognize(self, piece: Any, model: Any = None) -> tuple[list[tuple[str, float]], float]:
        """(the characters with where the middle of each is, 0 to 1; how sure it is)."""
        np = self.np
        wide = max(16, min(REC_SIDE, math.ceil(REC_HEIGHT * piece.width / piece.height)))
        room = np.zeros((1, 3, REC_HEIGHT, max(wide, 320)), np.float32)
        pixels = np.asarray(piece.resize((wide, REC_HEIGHT), self.Image.Resampling.BILINEAR), np.float32)
        room[0, :, :, :wide] = ((pixels[:, :, ::-1] / 255 - 0.5) / 0.5).transpose(2, 0, 1)
        steps = (model or self.rec).run(None, {self.rec_in: room})[0][0]
        best, sure = steps.argmax(1), steps.max(1)
        chars: list[tuple[str, float]] = []
        total, last = 0.0, 0
        share = room.shape[3] / len(best) / wide
        i = 0
        while i < len(best):
            k, end = int(best[i]), i + 1
            while end < len(best) and best[end] == k:
                end += 1
            if k and k != last and k < len(self.chars):
                chars.append((self.chars[k], min(1.0, (i + end) / 2 * share)))
                total += float(sure[i:end].max())
            last, i = k, end
        return chars, total / len(chars) if chars else 0.0

    def read(self, image: Any) -> list[list[tuple[str, Box]]] | None:
        """The words by line; None when there is more text than can be read soon."""
        found: list[tuple[Any, bool, list[tuple[str, float]], float, tuple[int, int, int, int]]] = []
        boxes = self.find(image)
        def turn(piece: Any) -> Any:
            return piece.transpose(self.Image.Transpose.ROTATE_90)

        lengths = [REC_HEIGHT * max(r - l, b - t) / max(1.0, min(r - l, b - t)) for l, t, r, b in boxes]
        length, t0 = sum(lengths), time.perf_counter()
        if length > REC_LENGTH:
            return None
        for i, box in enumerate(boxes):
            if too_slow(sum(lengths[:i]), length, time.perf_counter() - t0):
                return None
            left, top, right, bottom = (int(v + 0.5) for v in box)  # a shared edge stays one
            if right - left < 2 or bottom - top < 2:
                continue
            piece = image.crop((left, top, right, bottom))
            (chars, sure), upright = self.recognize(piece), True
            if piece.height > 1.5 * piece.width:  # one narrow character, or a line set downwards
                turned = self.recognize(turn(piece))
                if turned[1] > sure:
                    (chars, sure), upright = turned, False
            if sure >= REC_SURE:
                found.append((piece if upright else turn(piece), upright, chars, sure, (left, top, right, bottom)))
        if self.careful is not None:
            self.read_again(found)
        out: list[list[tuple[str, Box]]] = []
        for _piece, upright, chars, _sure, (left, top, right, bottom) in found:
            along, height = (right - left, bottom - top) if upright else (bottom - top, right - left)
            line: list[tuple[str, Box]] = []
            for word, a, b in split_words([(ch, at * along) for ch, at in chars], along, height):
                line.append((word, (
                    (left + a, float(top), left + b, float(bottom)) if upright
                    else (float(left), top + a, float(right), top + b)
                )))
            if line:
                out.append(line)
        return out


    def read_again(self, found: list[Any]) -> None:
        """The lines `rec` was not sure of, by the larger model, as far as the time goes."""
        t0 = time.perf_counter()
        for i in sorted(range(len(found)), key=lambda i: found[i][3]):
            piece, upright, _chars, sure, box = found[i]
            if sure >= CAREFUL_SURE or time.perf_counter() - t0 > CAREFUL_BUDGET_S:
                return
            chars, again = self.recognize(piece, self.careful)
            if again >= REC_SURE:
                found[i] = (piece, upright, chars, again, box)


def main() -> int:
    source, answers = sys.stdin.buffer, sys.stdout
    sys.stdout = sys.stderr  # what a library prints never gets between the answers

    def answer(what: dict[str, Any]) -> None:
        answers.write(json.dumps(what, ensure_ascii=True) + "\n")
        answers.flush()

    try:
        reader = Reader(*sys.argv[1:3])
    except BaseException as exc:  # noqa: BLE001 - whatever it is, the caller hears of it
        answer({"error": f"{type(exc).__name__}: {exc}"[:300]})
        return 1
    answer({"ready": True})
    while True:
        head = source.read(HEAD.size)
        if len(head) < HEAD.size:
            return 0
        size = HEAD.unpack(head)
        raw = source.read(size[0] * size[1] * 3)
        if len(raw) < size[0] * size[1] * 3:
            return 0
        try:
            answer({"lines": reader.read(reader.Image.frombytes("RGB", size, raw))})
        except Exception as exc:
            answer({"error": type(exc).__name__})  # its message may hold what was read


if __name__ == "__main__":
    sys.exit(main())
