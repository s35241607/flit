"""Text in a picture of the screen, read on this machine by Windows' own OCR
(Windows.Media.Ocr): nothing leaves the computer.

The engine reads one language at a time, so a picture is read with each installed
language Flit knows and the reading that fits its own script is kept. It is quick
(20-160 ms each) but misreads small Chinese text, so it gives the original text at once
while the translation is made from the picture itself (screen_capture.py).
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PIL import Image

# Asked in this order; the first installed tag of each group is used.
OCR_LANGUAGES: tuple[tuple[str, ...], ...] = (
    ("en-US", "en-GB"),
    ("zh-Hant-TW", "zh-Hant-HK", "zh-Hans-CN"),
    ("ja", "ja-JP"),
    ("ko", "ko-KR"),
)
OCR_UPSCALE = 2  # screen text is small for the engine: twice the size reads better
# ...but not a large part of the screen: four times the pixels to read.
OCR_UPSCALE_AREA = 1_200_000
WORD_GAP = 0.16  # of the line's height: words closer than this have no space between them
KEEP_LETTERS = 0.95  # of a line, for another engine's reading of it to be taken
COLUMN_LINES = 3  # of a column of running text, at least
COLUMN_WIDTH = 10  # ...each this many times as wide as it is high
# The languages are read at the same time (a 4K picture: 2.6 s instead of 4.2 s) where that
# leaves processors for the picker, which goes on drawing meanwhile; else one by one.
OCR_TOGETHER = (os.cpu_count() or 1) >= 8
OCR_MAX_SIDE = 10000  # OcrEngine.MaxImageDimension

# A word (one character in Chinese and Japanese) and its box in the picture's pixels.
Word = tuple[str, tuple[float, float, float, float]]
Line = list[Word]

_CJK = r"\u2e80-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef"
_CJK_GAP = re.compile(rf"(?<=[{_CJK}])[ \t]+(?=[{_CJK}])")
_CJK_COMMA = re.compile(rf"(?<=[{_CJK}])[ \t]*,[ \t]*(?=[{_CJK}]|$)")
_IS_CJK = re.compile(r"[\u3041-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
_WORD = re.compile(r"[\u3041-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]|[^\W\u3041-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]+(?:['’.,:/@_-][^\W\u3041-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]+)*")
_KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
_HANGUL = re.compile(r"[\uac00-\ud7af]")
_HAN = re.compile(r"[\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")

log = logging.getLogger("flit")
_lock = threading.Lock()
_winrt: dict[str, Any] | None = None


class OcrUnavailable(Exception):
    """This Windows has no OCR language Flit can use."""


def tidy_line(line: str) -> str:
    """The engine puts a space between any two Chinese / Japanese characters, and reads a
    full-width comma as an ASCII one."""
    line = _CJK_COMMA.sub("，", line)
    return _CJK_GAP.sub("", line).strip()


def pick_language(readings: dict[str, str]) -> str:
    """The key of the reading in the language the text is written in. Every engine returns something
    for any picture: only the Japanese one writes kana and only the Korean one Hangul,
    the Chinese one knows far more Han characters than the English one, which reads
    Latin text best (it never turns an "l" into a Han stroke)."""
    ja, ko = readings.get("ja", ""), readings.get("ko", "")
    zh, en = readings.get("zh", ""), readings.get("en", "")
    kana, ja_han = len(_KANA.findall(ja)), len(_HAN.findall(ja))
    if kana >= 2 and kana * 4 >= ja_han:
        return "ja"
    if len(_HANGUL.findall(ko)) >= 2:
        return "ko"
    han = len(_HAN.findall(zh))
    # A few Han characters beside much Latin text are misread letters or icons.
    if han >= 2 and han * 8 >= len(_LATIN.findall(en)):
        return "zh"
    return next((k for k in ("en", "zh", "ja", "ko") if readings.get(k)), next(iter(readings), ""))


def _load() -> dict[str, Any]:
    """The WinRT types, through reflection: pythonnet cannot import them, but .NET
    Framework projects them. Loaded once, on the first capture (about 0.2 s)."""
    global _winrt
    if _winrt is not None:
        return _winrt
    import clr  # type: ignore

    asm = clr.AddReference("System.Runtime.WindowsRuntime")
    clr.AddReference("System.Core")
    from System import Type  # type: ignore

    def winrt(name: str, assembly: str) -> Any:
        found = Type.GetType(f"{name}, {assembly}, ContentType=WindowsRuntime")
        if found is None:
            raise OcrUnavailable(name)
        return found

    def method(owner: Any, name: str, params: int, generic: bool = False, first: str = "") -> Any:
        for m in owner.GetMethods():
            if m.Name != name or bool(m.IsGenericMethodDefinition) != generic:
                continue
            ps = m.GetParameters()
            if len(ps) == params and (not first or ps[0].ParameterType.Name == first):
                return m
        raise OcrUnavailable(name)

    engine = winrt("Windows.Media.Ocr.OcrEngine", "Windows.Foundation")
    result = winrt("Windows.Media.Ocr.OcrResult", "Windows.Foundation")
    line = winrt("Windows.Media.Ocr.OcrLine", "Windows.Foundation")
    word = winrt("Windows.Media.Ocr.OcrWord", "Windows.Foundation")
    bitmap = winrt("Windows.Graphics.Imaging.SoftwareBitmap", "Windows.Graphics")
    extensions = asm.GetType("System.WindowsRuntimeSystemExtensions")
    buffers = asm.GetType("System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions")
    from System import Array  # type: ignore
    from System.Linq import Enumerable  # type: ignore
    import System  # type: ignore

    enumerable = clr.GetClrType(Enumerable)
    to_array = method(enumerable, "ToArray", 1, generic=True)
    _winrt = {
        "language": winrt("Windows.Globalization.Language", "Windows.Globalization"),
        "pixels": winrt("Windows.Graphics.Imaging.BitmapPixelFormat", "Windows.Graphics"),
        "create": engine.GetMethod("TryCreateFromLanguage"),
        "recognize": engine.GetMethod("RecognizeAsync"),
        "copy": method(bitmap, "CreateCopyFromBuffer", 4),
        "as_buffer": method(buffers, "AsBuffer", 1),
        "as_task": method(extensions, "AsTask", 1, generic=True, first="IAsyncOperation`1").MakeGenericMethod(
            Array[System.Type]([result])
        ),
        "to_array": to_array.MakeGenericMethod(Array[System.Type]([line])),
        "words_to_array": to_array.MakeGenericMethod(Array[System.Type]([word])),
        "lines": result.GetProperty("Lines"),
        "text": line.GetProperty("Text"),
        "words": line.GetProperty("Words"),
        "word_text": word.GetProperty("Text"),
        "word_rect": word.GetProperty("BoundingRect"),
        "engines": {},
    }
    return _winrt


def _engine_for(rt: dict[str, Any], tags: tuple[str, ...]) -> Any | None:
    if tags in rt["engines"]:
        return rt["engines"][tags]
    from System import Activator, Array, Object  # type: ignore

    found = None
    for tag in tags:
        lang = Activator.CreateInstance(rt["language"], Array[Object]([tag]))
        found = rt["create"].Invoke(None, Array[Object]([lang]))
        if found is not None:
            break
    rt["engines"][tags] = found
    return found


def _as_net_bytes(raw: bytes) -> Any:
    """`raw` as a .NET byte[], copied in one go: Array[Byte](raw) converts byte by byte
    holding the GIL, which froze Flit for seconds on a large part of the screen."""
    import ctypes

    from System import Array, Byte, IntPtr  # type: ignore
    from System.Runtime.InteropServices import Marshal  # type: ignore

    out = Array.CreateInstance(Byte, len(raw))
    address = ctypes.cast(ctypes.c_char_p(raw), ctypes.c_void_p).value
    Marshal.Copy.Overloads[IntPtr, Array[Byte], int, int](IntPtr(address), out, 0, len(raw))
    return out


def free_memory() -> None:
    """Have .NET give back the pictures of a capture that is over (some 30 MB for each
    reading of a 4K screen): it collects only when something new is made, and an idle Flit
    makes nothing. The collections run beside the other threads. Not on the UI thread: it
    waits in between, because the first one only lets the finalizers unpin the pictures."""
    try:
        from System import GC, GCCollectionMode  # type: ignore

        GC.Collect(2, GCCollectionMode.Forced, False)
        time.sleep(0.25)
        GC.Collect(2, GCCollectionMode.Forced, False)
    except Exception:
        log.debug("collection failed", exc_info=True)


def read_lines(image: Image.Image) -> list[Line]:
    """The words in `image`, by line, with where each one is ([] when there are none).
    Raises OcrUnavailable when Windows has none of the languages. Never call it on the UI
    thread."""
    import System  # type: ignore  # noqa: F401  (pythonnet is loaded by pywebview)
    from PIL import Image

    with _lock:
        rt = _load()
        from System import Array, Enum, IDisposable, Int32, Object  # type: ignore

        def call(method: Any, target: Any, *args: Any) -> Any:
            return method.Invoke(target, Array[Object](list(args)))

        img = image.convert("RGB")
        small = img.width * img.height <= OCR_UPSCALE_AREA and max(img.size) * OCR_UPSCALE <= OCR_MAX_SIDE
        if small:
            img = img.resize((img.width * OCR_UPSCALE, img.height * OCR_UPSCALE), Image.Resampling.BICUBIC)
        img.thumbnail((OCR_MAX_SIDE, OCR_MAX_SIDE))
        scale = img.width / image.width
        # Bytes in Windows' order (BGRA).
        raw = img.convert("RGBA").tobytes("raw", "BGRA")
        bitmap = call(
            rt["copy"], None, call(rt["as_buffer"], None, _as_net_bytes(raw)),
            Enum.Parse(rt["pixels"], "Bgra8"), Int32(img.width), Int32(img.height),
        )
        del img, raw  # some 60 MB of a 4K screen, not needed while it is read
        found: dict[str, list[Any]] = {}
        readings: dict[str, str] = {}
        tasks: list[tuple[str, Any]] = []
        failed: Exception | None = None
        try:
            for tags in OCR_LANGUAGES:
                engine = _engine_for(rt, tags)
                if engine is None:
                    continue
                task = call(rt["as_task"], None, call(rt["recognize"], engine, bitmap))
                tasks.append((tags[0][:2], task))
                if not OCR_TOGETHER:
                    task.Wait()
        finally:
            for _key, task in tasks:  # every one, before the picture they read goes
                try:
                    task.Wait()
                except Exception as exc:
                    failed = failed or exc
            IDisposable(bitmap).Dispose()
        if failed is not None:
            raise failed
        for key, task in tasks:
            lines = call(rt["to_array"], None, rt["lines"].GetValue(task.Result))
            found[key] = list(lines)
            readings[key] = "\n".join(str(rt["text"].GetValue(line)) for line in lines)
        if not readings:
            raise OcrUnavailable("no language")

        def words_of(key: str) -> list[Line]:
            out: list[Line] = []
            for line in found[key]:
                words: Line = []
                for word in call(rt["words_to_array"], None, rt["words"].GetValue(line)):
                    r = rt["word_rect"].GetValue(word)
                    x, y = float(r.X) / scale, float(r.Y) / scale
                    words.append((
                        str(rt["word_text"].GetValue(word)),
                        (x, y, x + float(r.Width) / scale, y + float(r.Height) / scale),
                    ))
                if words:
                    out.append(words)
            return out

        # Only the words that are used are fetched: each one is a few calls into .NET.
        key = pick_language(readings)
        lines = words_of(key)
        if key != "en" and readings.get("en"):
            english = words_of("en")
            lines = with_missing_words(with_english_lines(lines, english), english, cjk=False)
        if key == "zh" and readings.get("ja"):
            lines = with_missing_words(lines, words_of("ja"), cjk=True)
        return reading_order(lines)


def _extent(piece: Line) -> tuple[float, float, float, float]:
    return (
        min(r[0] for _w, r in piece), min(r[1] for _w, r in piece),
        max(r[2] for _w, r in piece), max(r[3] for _w, r in piece),
    )


def reading_order(lines: list[Line]) -> list[Line]:
    """The lines as they are read. The engine cuts one line of the screen into pieces at
    any wider gap and returns them in an order of its own (the start of every line, then
    their ends). Pieces side by side become one line, from top to bottom; only text set in
    columns is read a column at a time."""
    rows: list[list[tuple[tuple[float, float, float, float], Line]]] = []
    pieces = [(_extent(line), line) for line in lines if line]
    for box, line in sorted(pieces, key=lambda p: p[0][1] + p[0][3]):
        for row in reversed(rows[-4:]):
            # The tallest piece stands for the row: a lone comma or dash says little.
            top, bottom = max(((r[1], r[3]) for r, _l in row), key=lambda s: s[1] - s[0])
            shared = min(bottom, box[3]) - max(top, box[1])
            beside = all(box[0] >= r[2] - 1 or box[2] <= r[0] + 1 for r, _l in row)
            if beside and shared >= 0.5 * min(bottom - top, box[3] - box[1]):
                row.append((box, line))
                break
        else:
            rows.append([(box, line)])
    for row in rows:
        row.sort(key=lambda p: p[0][0])

    out: list[Line] = []
    i = 0
    while i < len(rows):
        end, split = _columns(rows, i)
        if end > i:
            for left in (True, False):
                for row in rows[i:end]:
                    words = [w for box, line in row if (box[2] <= split) == left for w in line]
                    if words:
                        out.append(words)
            i = end
        else:
            out.append([w for _box, line in rows[i] for w in line])
            i += 1
    return out


def _columns(rows: list[list[Any]], start: int) -> tuple[int, float]:
    """(end, x): rows[start:end] are two columns of running text either side of x. Labels
    with their values, a table or a path with a button after it are not: a column's lines
    are long, and there are at least COLUMN_LINES of them on each side."""
    free: list[tuple[float, float]] = []
    best = (start, 0.0)
    for j in range(start, len(rows)):
        row = rows[j]
        gaps = [(a[0][2], b[0][0]) for a, b in zip(row, row[1:])]
        gaps += [(float("-inf"), row[0][0][0]), (row[-1][0][2], float("inf"))]
        free = gaps if j == start else [
            (max(a, c), min(b, d)) for a, b in free for c, d in gaps if min(b, d) > max(a, c)
        ]
        height = max(box[3] - box[1] for box, _line in rows[start])
        found = False
        for a, b in free:
            if b - a < height or a == float("-inf") or b == float("inf"):
                continue
            sides = [[box for r in rows[start:j + 1] for box, _line in r if (box[2] <= a) == left] for left in (True, False)]
            if all(sum(box[2] - box[0] >= COLUMN_WIDTH * height for box in side) >= COLUMN_LINES for side in sides):
                best, found = (j + 1, a), True
                break
        if not found and not any(b - a >= height for a, b in free):
            break
    return best


def _line_has_cjk(line: Line) -> bool:
    return any(_IS_CJK.search(word) for word, _rect in line)


def _letters(words: list[Word]) -> int:
    return sum(ch.isalnum() for word, _rect in words for ch in word)


def _inside(words: list[Word], box: tuple[float, float, float, float]) -> list[Word]:
    return [
        (w, r) for w, r in words if box[0] <= (r[0] + r[2]) / 2 <= box[2] and box[1] <= (r[1] + r[3]) / 2 <= box[3]
    ]


def with_english_lines(lines: list[Line], english: list[Line]) -> list[Line]:
    """`lines`, a Chinese, Japanese or Korean reading, with the lines that hold no such
    character as the English engine read them: the others write "PIease" and "t0". It often
    reads half a line only ("Syncing C:" of a whole path), so its reading is taken only
    where nothing is lost: for the line, else word by word."""
    out: list[Line] = []
    words = [w for other in english for w in other]
    for line in lines:
        if not _line_has_cjk(line):
            better = _inside(words, _extent(line))
            if _letters(better) < KEEP_LETTERS * _letters(line):
                better = []
                for word in line:
                    same = _inside(words, word[1])
                    better += same if same and _letters(same) >= _letters([word]) else [word]
            line = better or line
        out.append(line)
    return out


def with_missing_words(lines: list[Line], other: list[Line], cjk: bool) -> list[Line]:
    """`lines` with the words only another engine found: each leaves some out. Of the
    Japanese one the characters (`cjk`), of the English one the words of letters."""
    out = [list(line) for line in lines]
    taken = [r for line in lines for _w, r in line]
    extents = [_extent(line) for line in lines]
    for line in other:
        if not line:
            continue
        new: Line = []
        _l, top, _r, bottom = _extent(line)
        near = [t for t in taken if min(bottom, t[3]) > max(top, t[1])]  # the others touch no word of it
        for word, r in line:
            wanted = _IS_CJK.search(word) if cjk else sum(ch.isalnum() for ch in word) >= 3
            if not wanted or any(
                min(r[2], t[2]) - max(r[0], t[0]) > 0.2 * (r[2] - r[0]) and min(r[3], t[3]) > max(r[1], t[1])
                for t in near
            ):
                continue
            home = next((
                i for i, e in enumerate(extents)
                if e[0] <= (r[0] + r[2]) / 2 <= e[2] and min(e[3], r[3]) - max(e[1], r[1]) >= 0.5 * (r[3] - r[1])
            ), None)
            if home is None:
                new.append((word, r))
            else:
                out[home].append((word, r))
                out[home].sort(key=lambda w: w[1][0])
        if new and (not cjk or len(new) > 1):  # a character on its own is a misread icon
            out.append(new)
    return out


def count_words(text: str) -> int:
    """As a word processor counts: a Chinese or Japanese character is one, and so is a
    Latin word or a number."""
    return len(_WORD.findall(text))


def join_words(line: Line) -> str:
    """The words of a line with a space only where one shows: the engine cuts "10" and
    "C:\\Users" into words that touch."""
    if not line:
        return ""
    near = WORD_GAP * max(r[3] - r[1] for _w, r in line)
    out = line[0][0]
    for (_before, a), (word, b) in zip(line, line[1:]):
        out += ("" if abs(b[0] - a[2]) < near else " ") + word
    return out


def lines_text(lines: list[Line]) -> str:
    texts = (tidy_line(join_words(line)) for line in lines)
    return "\n".join(t for t in texts if t)


def read_text(image: Image.Image) -> str:
    """The text in `image`, line by line ("" when there is none)."""
    return lines_text(read_lines(image))
