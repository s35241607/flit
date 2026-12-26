"""Text in a picture of the screen, read on this machine by Windows' own OCR
(Windows.Media.Ocr): nothing leaves the computer.

The engine reads one language at a time, so a picture is read with each installed
language Flit knows (Traditional and Simplified Chinese are two of them) and each line is
kept as the engine of its own script read it. It is quick (20-160 ms each) but misreads
small Chinese text, so it gives the original text at once
while the translation is made from the picture itself (screen_capture.py).
"""

from __future__ import annotations

import logging
import os
import re
import threading
import time
from collections.abc import Callable
from difflib import SequenceMatcher
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from PIL import Image

# The engines by a short name; the first installed tag of each is used. "zh" writes
# Traditional and "cn" Simplified Chinese: each misreads the other's characters (the
# Traditional one read 没 as 氵殳 and 头 as 矢).
OCR_LANGUAGES: dict[str, tuple[str, ...]] = {
    "en": ("en-US", "en-GB"),
    "zh": ("zh-Hant-TW", "zh-Hant-HK"),
    "cn": ("zh-Hans-CN", "zh-Hans-SG"),
    "ja": ("ja", "ja-JP"),
    "ko": ("ko", "ko-KR"),
}
# What Settings says about: the languages Flit promises to read.
OCR_NAMES = {"zh": "繁體中文", "cn": "簡體中文", "en": "英文", "ja": "日文"}
OCR_UPSCALE = 2  # screen text is small for the engine: twice the size reads better
# ...but not a large part of the screen: four times the pixels to read.
OCR_UPSCALE_AREA = 1_200_000
# At some sizes the engines lose characters or a whole line, of large text and of a word or
# two on their own above all. Where they agree less than this about what a small picture says
# (0 to 1), it is read again with its lines this many pixels high; one of few characters
# beside itself, since a longer line is found more often (23 of 45 labels before, 34 after).
OCR_AGREE = 0.7
OCR_AGREE_FEW = 0.85
OCR_FEW = 40  # characters
OCR_LINE_SIZES = (28, 40)
OCR_TWICE_AREA = 600_000  # pixels at most in the picture that shows it twice
WORD_GAP = 0.16  # of the line's height: words closer than this have no space between them
KEEP_LETTERS = 0.95  # of a line, for another engine's reading of it to be taken
KEEP_LARGE = 0.8  # of what was read, for a reading at another size or by another script's engine
AGREE_CHARS = 300  # compared at most
_HAN_KEYS = ("zh", "cn", "ja")  # the engines that read Han characters
COLUMN_LINES = 3  # of a column of running text, at least
COLUMN_WIDTH = 10  # ...each this many times as wide as it is high
# The languages are read at the same time (a 4K picture: 2.6 s instead of 4.2 s) where that
# leaves processors for the picker, which goes on drawing meanwhile; else one by one.
OCR_TOGETHER = (os.cpu_count() or 1) >= 8
OCR_MAX_SIDE = 10000  # OcrEngine.MaxImageDimension
# Marks of punctuation (and now and then a word) the engine left out are read again from the
# picture around them, twice: what it leaves out changes with the size and the words beside.
GAP_READINGS = ((20, 10), (28, 5))  # (pixels a line is high, words read along on either side)
GAP_REACH = 1.5  # heights of the line from a word to the mark after it ("」" leaves half a
# character empty, and the marks of Taiwan's fonts stand in the middle of theirs)
GAP_AREA = 2_000_000  # pixels at most in that second picture
GAP_INK = 0.45  # of a line's strongest contrast: fainter is the soft edge of a letter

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
_MARKS = frozenset("，。、；：？！「」『』（）《》〈〉【】〔〕…—～,.;:?!()[]\"'“”‘’%/-+&")
_END_MARKS = frozenset("，。、；：？！」』）》〉】〕…,.;:?!)]")
_ROUND = frozenset("0oOQ°·•")  # what the engine makes of a "。" on its own
# Strokes no text is written with, and the marks they are.
_STROKES = {"亅": "」", "丶": "、"}

log = logging.getLogger("flit")
_lock = threading.Lock()
_winrt: dict[str, Any] | None = None


class OcrUnavailable(Exception):
    """This Windows has no OCR language Flit can use."""


class NotWanted(Exception):
    """The reading was given up: nobody needs what it would find any more."""


def tidy_line(line: str) -> str:
    """The engine puts a space between any two Chinese / Japanese characters, and reads a
    full-width comma as an ASCII one."""
    line = _CJK_COMMA.sub("，", line)
    return _CJK_GAP.sub("", line).strip()


def _only_in(text: str, charset: str, other: str) -> int:
    """How many Han characters of `text` are in `charset` but not in `other`."""
    return sum(bool(ch.encode(charset, "ignore")) and not ch.encode(other, "ignore") for ch in _HAN.findall(text))


def pick_chinese(zh: str, cn: str) -> str:
    """"zh" or "cn", by the characters only one of the two scripts has (GB 2312 holds the
    simplified ones, Big5 the traditional ones). Both readings count: each engine still
    gets most characters of the other script right. Without any the two scripts are the same."""
    both = zh + cn
    simplified, traditional = _only_in(both, "gb2312", "big5"), _only_in(both, "big5", "gb2312")
    if simplified == traditional:
        return "zh" if len(_HAN.findall(zh)) >= len(_HAN.findall(cn)) else "cn"
    return "cn" if simplified > traditional else "zh"


def pick_language(readings: dict[str, str]) -> str:
    """The key of the reading in the language the text is written in. Every engine returns something
    for any picture: only the Japanese one writes kana and only the Korean one Hangul,
    the Chinese ones know far more Han characters than the English one, which reads
    Latin text best (it never turns an "l" into a Han stroke)."""
    ja, ko = readings.get("ja", ""), readings.get("ko", "")
    zh, cn, en = readings.get("zh", ""), readings.get("cn", ""), readings.get("en", "")
    kana, ja_han = _KANA.findall(ja), len(_HAN.findall(ja))
    # The Japanese engine makes one and the same kana of a character it does not know (ま of
    # 卖, twice in a line), but "の" on its own is Japanese.
    if (len(set(kana)) >= 2 or "の" in kana) and len(kana) * 4 >= ja_han:
        return "ja"
    if len(_HANGUL.findall(ko)) >= 2:
        return "ko"
    han = max(len(_HAN.findall(zh)), len(_HAN.findall(cn)))
    # A few Han characters beside much Latin text are misread letters or icons.
    if han >= 2 and han * 8 >= len(_LATIN.findall(en)):
        found = pick_chinese(zh, cn)
        return found if readings.get(found) else ("zh" if zh else "cn")
    return next((k for k in ("en", "zh", "cn", "ja", "ko") if readings.get(k)), next(iter(readings), ""))


def agreement(readings: dict[str, str], key: str) -> float:
    """How well the reading `key` is borne out by another engine's, 0 to 1. Each knows the
    Han characters of the others in part, and what they make of a bad picture differs.
    Letters are left to the English engine, which hardly ever fails."""
    if key not in _HAN_KEYS:
        return 1.0 if readings.get(key) else 0.0
    own = _HAN.findall(readings.get(key, ""))[:AGREE_CHARS]
    if not own:
        return 0.0
    return max((
        SequenceMatcher(None, own, _HAN.findall(readings.get(k, ""))[:AGREE_CHARS], autojunk=False).ratio()
        for k in _HAN_KEYS if k != key
    ), default=1.0)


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
    if found is not None:  # one that is missing may be installed while Flit runs (2 ms to ask)
        rt["engines"][tags] = found
    return found


def installed_languages() -> dict[str, bool]:
    """Which of the languages in OCR_NAMES this Windows can read. Not on the UI thread."""
    import System  # type: ignore  # noqa: F401

    with _lock:
        try:
            rt = _load()
        except OcrUnavailable:
            return dict.fromkeys(OCR_NAMES, False)
        return {key: _engine_for(rt, OCR_LANGUAGES[key]) is not None for key in OCR_NAMES}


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


def read_lines(image: Image.Image, wanted: Callable[[], bool] = lambda: True) -> list[Line]:
    """The words in `image`, by line, with where each one is ([] when there are none).
    Raises OcrUnavailable when Windows has none of the languages, and NotWanted soon after
    `wanted` has turned False: the work between the engine's readings holds the GIL. Never
    call it on the UI thread."""
    import System  # type: ignore  # noqa: F401  (pythonnet is loaded by pywebview)
    from PIL import Image

    with _lock:
        rt = _load()
        from System import Array, Enum, IDisposable, Int32, Object  # type: ignore

        def go_on() -> None:
            if not wanted():
                raise NotWanted

        def call(method: Any, target: Any, *args: Any) -> Any:
            return method.Invoke(target, Array[Object](list(args)))

        small = image.width * image.height <= OCR_UPSCALE_AREA and max(image.size) * OCR_UPSCALE <= OCR_MAX_SIDE
        first_scale = min(float(OCR_UPSCALE if small else 1), OCR_MAX_SIDE / max(image.size))

        def as_bitmap(picture: Image.Image) -> Any:
            # Bytes in Windows' order (BGRA).
            raw = picture.convert("RGBA").tobytes("raw", "BGRA")
            return call(
                rt["copy"], None, call(rt["as_buffer"], None, _as_net_bytes(raw)),
                Enum.Parse(rt["pixels"], "Bgra8"), Int32(picture.width), Int32(picture.height),
            )

        def look(bitmap: Any, languages: dict[str, tuple[str, ...]]) -> dict[str, list[Any]]:
            """The engine's lines in each of `languages` that is installed; `bitmap` is gone after."""
            tasks: list[tuple[str, Any]] = []
            failed: Exception | None = None
            try:
                for key, tags in languages.items():
                    engine = _engine_for(rt, tags)
                    if engine is None:
                        continue
                    task = call(rt["as_task"], None, call(rt["recognize"], engine, bitmap))
                    tasks.append((key, task))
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
            return {
                key: list(call(rt["to_array"], None, rt["lines"].GetValue(task.Result))) for key, task in tasks
            }

        def words_of(lines: list[Any], scale: float) -> list[Line]:
            out: list[Line] = []
            for line in lines:
                go_on()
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

        def read_at(scale: float, twice: bool = False) -> tuple[str, list[Line], float]:
            go_on()
            size = max(1, round(image.width * scale)), max(1, round(image.height * scale))
            img = image.convert("RGB")
            if size != img.size:
                img = img.resize(size, Image.Resampling.BICUBIC)
            if twice:
                pair = Image.new("RGB", (2 * img.width, img.height))
                pair.paste(img, (0, 0))
                pair.paste(img, (img.width, 0))
                img = pair
            bitmap = as_bitmap(img)
            del img  # some 30 MB of a 4K screen, not needed while it is read
            found = look(bitmap, OCR_LANGUAGES)
            go_on()
            readings = {
                key: "\n".join(str(rt["text"].GetValue(line)) for line in lines) for key, lines in found.items()
            }
            if not readings:
                raise OcrUnavailable("no language")
            # Only the words that are used are fetched: each one is a few calls into .NET.
            key = pick_language(readings)
            fetched = {key: words_of(found[key], scale)}

            def words(other: str) -> list[Line]:
                if other not in fetched:
                    fetched[other] = words_of(found[other], scale)
                return fetched[other]

            lines = fetched[key]
            if key in _HAN_KEYS:
                others = [k for k in _HAN_KEYS if k != key and readings.get(k)]
                lines = with_own_language(lines, key, {k: words(k) for k in others})
            go_on()
            if key != "en" and readings.get("en"):
                lines = with_missing_words(with_english_lines(lines, words("en")), words("en"), cjk=False)
            if key in ("zh", "cn"):
                for other in others:  # the other Chinese one first
                    go_on()
                    lines = with_missing_words(lines, words(other), cjk=True)
            # With one engine for Han characters there is nothing to compare.
            alone = sum(k in found for k in _HAN_KEYS) < 2
            agreed = 1.0 if alone and lines else agreement(readings, key)
            return key, fold_twice(lines, image.width) if twice else lines, agreed

        key, lines, agreed = read_at(first_scale)
        few = sum(len(_HAN.findall(w)) for line in lines for w, _r in line) < OCR_FEW
        enough = OCR_AGREE_FEW if few else OCR_AGREE
        high = ink_height(image.convert("L")) if small and agreed < enough else 0
        for size in OCR_LINE_SIZES if high else ():
            scale = min(size / high, 4.0)
            area = image.width * image.height * scale * scale * 2
            again = read_at(scale, twice=few and area <= OCR_TWICE_AREA)
            # Not where small text beside the large went missing at that size.
            if again[2] > agreed and covers(again[1], lines):
                key, lines, agreed = again
            if agreed >= enough:
                break
        go_on()
        lines = reading_order(lines)
        if key not in ("zh", "cn"):
            return lines
        lines = [[(_STROKES.get(word, word), r) for word, r in line] for line in lines]
        try:
            gray = image.convert("L")
            gaps = find_gaps(gray, lines)
            go_on()
            if gaps:
                sheet, places = gap_sheet(gray, lines, gaps)
                reread = look(as_bitmap(sheet), {key: OCR_LANGUAGES[key]})
                words = [w for line in words_of(reread.get(key, []), 1.0) for w in line]
                lines = fill_gaps(lines, places, words)
        except NotWanted:
            raise
        except Exception:  # what was read stands without them
            log.warning("reading the gaps again failed", exc_info=True)
        return lines


# A gap: the line, the word before it, and the ink in it (from, to) that no word covers.
Gap = tuple[int, int, list[tuple[float, float]]]
# Where a gap's part of a line went: the gap, and scale, left, top there; left, top in the
# picture; the bottom there.
Place = tuple[Gap, float, float, float, float, float, float]


def _height(line: Line) -> float:
    return max(r[3] - r[1] for _w, r in line)


def ink_between(row: list[int], start: int, line: Line) -> list[Gap]:
    """The gaps of a line (its number is left 0): `row` says for each column of pixels from
    `start` on whether anything is drawn there."""
    out: list[Gap] = []
    height = _height(line)
    for i, (_word, r) in enumerate(line):
        last = i + 1 == len(line)
        # Further off after the last word is an icon.
        end = r[2] + GAP_REACH * height if last else line[i + 1][1][0]
        if end - r[2] < 0.12 * height:
            continue
        ink: list[tuple[float, float]] = []
        for x in range(max(start, int(r[2]) + 2), min(start + len(row), int(end) - (0 if last else 1))):
            if not row[x - start]:
                continue
            if ink and x - ink[-1][1] <= 0.3 * height:
                ink[-1] = (ink[-1][0], x + 1)
            else:
                ink.append((x, x + 1))
        ink = [run for run in ink if run[1] - run[0] >= 2]
        if ink:
            out.append((0, i, ink))
    return out


def find_gaps(gray: Image.Image, lines: list[Line]) -> list[Gap]:
    """Where a line of Chinese has something drawn that was not read."""
    from PIL import Image, ImageChops

    out: list[Gap] = []
    for n, line in enumerate(lines):
        if not _line_has_cjk(line):
            continue
        x0, y0, x1, y1 = _extent(line)
        height = _height(line)
        if y1 - y0 > 2 * height:
            continue
        left = max(0, int(x0))
        band = gray.crop((left, max(0, int(y0)), min(gray.width, int(x1 + GAP_REACH * height) + 1), min(gray.height, int(y1) + 1)))
        shades = band.histogram()
        ground = max(range(256), key=shades.__getitem__)
        ink = ImageChops.difference(band, Image.new("L", band.size, ground))
        strongest = ink.getextrema()[1]
        if strongest < 24:
            continue
        row = ink.point([255 if v > GAP_INK * strongest else 0 for v in range(256)]).resize(
            (band.width, 1), Image.Resampling.BOX,
        )
        out += [(n, i, runs) for _n, i, runs in ink_between(list(row.tobytes()), left, line)]
    return out


def gap_sheet(gray: Image.Image, lines: list[Line], gaps: list[Gap]) -> tuple[Image.Image, list[Place]]:
    """One picture of all the gaps, each with the words around it on a line of its own."""
    from PIL import Image

    parts: list[tuple[Image.Image, int]] = []
    places: list[Place] = []
    space = max(text for text, _words in GAP_READINGS)
    y, widest = space, 0
    for (text, words), gap in ((reading, gap) for reading in GAP_READINGS for gap in gaps):
        n, i, _ink = gap
        line = lines[n]
        height = _height(line)
        near = _extent(line[max(0, i + 1 - words):i + 1 + words])
        box = (
            max(0, int(near[0] - 0.2 * height)), max(0, int(near[1] - 0.25 * height)),
            min(gray.width, int(near[2] + (GAP_REACH if i + 1 == len(line) else 0.2) * height)),
            min(gray.height, int(near[3] + 0.25 * height)),
        )
        scale = text / height
        size = max(1, round((box[2] - box[0]) * scale)), max(1, round((box[3] - box[1]) * scale))
        wide = max(widest, size[0])
        if wide * (y + size[1]) > GAP_AREA or max(wide, y + size[1]) + 3 * space > OCR_MAX_SIDE:
            break
        widest = wide
        parts.append((gray.crop(box).resize(size, Image.Resampling.BICUBIC), y))
        places.append((gap, scale, space, y, box[0], box[1], y + size[1]))
        y += size[1] + space
    sheet = Image.new("L", (widest + 2 * space, y))
    for part, top in parts:
        shades = part.histogram()
        # The line's own ground all along it: an edge would be read as a stroke.
        sheet.paste(max(range(256), key=shades.__getitem__), (0, top - space // 2, sheet.width, top + part.height + space // 2))
        sheet.paste(part, (space, top))
    return sheet, places


def fill_gaps(lines: list[Line], places: list[Place], words: list[Word]) -> list[Line]:
    """`lines` with what the second reading (`words`, where they are in the gap sheet)
    found in the gaps. Nothing that was read before changes. After the last word only a mark
    that can end a line is taken, and a word only where it joins the ones beside it: the
    rest is an icon."""
    out = [list(line) for line in lines]
    filled: set[tuple[int, int]] = set()
    for (n, i, ink), scale, left, top, x0, y0, bottom in places:
        if (n, i) in filled:
            continue
        line = lines[n]
        height = _height(line)
        last = i + 1 == len(line)
        new: Line = []
        for word, r in sorted(words, key=lambda w: w[1][0]):
            if not top <= (r[1] + r[3]) / 2 < bottom:
                continue
            box = (
                (r[0] - left) / scale + x0, (r[1] - top) / scale + y0,
                (r[2] - left) / scale + x0, (r[3] - top) / scale + y0,
            )
            middle = (box[0] + box[2]) / 2
            if not any(a - 1 <= middle <= b + 1 for a, b in ink):
                continue
            if box[0] < line[i][1][2] - 0.15 * height or (not last and box[2] > line[i + 1][1][0] + 0.15 * height):
                continue  # it holds a part of the word beside it
            word = _STROKES.get(word, word)
            if last and word in _ROUND and box[3] - box[1] < 0.5 * height and _IS_CJK.search(line[i][0][-1]):
                word = "。"
            new.append((word, box))
        after = line[i][1][2]
        kept: Line = []
        for word, box in new:
            if box[0] - after > GAP_REACH * height or not set(word) <= (_END_MARKS if last else _MARKS):
                break
            kept.append((word, box))
            after = box[2]
        if len(kept) < len(new) and not last:
            edges = [line[i][1][2], *(x for _w, b in new for x in (b[0], b[2])), line[i + 1][1][0]]
            joined = all(b - a <= 0.8 * height for a, b in zip(edges[::2], edges[1::2]))
            if joined and all(ch.isalnum() or ch in _MARKS for w, _b in new for ch in w):
                kept = new
        if kept:
            filled.add((n, i))
            out[n] += kept
    for line in out:
        line.sort(key=lambda w: w[1][0])
    return out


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


def ink_height(gray: Image.Image) -> int:
    """How high a line of text is in the picture (the middle one of its rows), from what is
    drawn alone: for when the engines found nothing. 0 when it holds no lines."""
    from PIL import Image, ImageChops

    shades = gray.histogram()
    ground = max(range(256), key=shades.__getitem__)
    ink = ImageChops.difference(gray, Image.new("L", gray.size, ground))
    strongest = ink.getextrema()[1]
    if strongest < 24:
        return 0
    marks = ink.point([255 if v > GAP_INK * strongest else 0 for v in range(256)])
    runs: list[int] = []
    run = 0
    for y in range(gray.height + 1):
        if y < gray.height and marks.crop((0, y, gray.width, y + 1)).getbbox():
            run += 1
        else:
            if run >= 6:
                runs.append(run)
            run = 0
    return sorted(runs)[len(runs) // 2] if runs else 0


def fold_twice(lines: list[Line], width: int) -> list[Line]:
    """What was read of a picture beside itself, laid over each other: the left one, and what
    only the right one gave."""
    left = [[w for w in line if (w[1][0] + w[1][2]) / 2 < width] for line in lines]
    right = [
        [(w, (r[0] - width, r[1], r[2] - width, r[3])) for w, r in line if (r[0] + r[2]) / 2 >= width]
        for line in lines
    ]
    left, right = [line for line in left if line], [line for line in right if line]
    return with_missing_words(with_missing_words(left, right, cjk=True), right, cjk=False) if left else right


def covers(lines: list[Line], before: list[Line]) -> bool:
    """Whether `lines` reach over what was read `before`, but for a little. Counting the
    characters would not tell: a bad reading makes several of one (氵殳 of 没)."""
    boxes = [_extent(line) for line in lines]
    words = [word for line in before for word in line]
    kept = [word for box in boxes for word in _inside(words, box)]
    return _letters(kept) >= KEEP_LARGE * _letters(words)


def with_own_language(lines: list[Line], key: str, others: dict[str, list[Line]]) -> list[Line]:
    """`lines`, as the engine `key` read them, with each line that is written in another
    language (Simplified under Traditional, a Japanese subtitle) as that one's engine read it."""
    words = {k: [w for line in other for w in line] for k, other in others.items()}
    out: list[Line] = []
    for line in lines:
        if _line_has_cjk(line) or key != "ja":
            box = _extent(line)
            there = {k: _inside(found, box) for k, found in words.items()}
            texts = {k: "".join(w for w, _r in found) for k, found in there.items()}
            texts[key] = "".join(w for w, _r in line)
            own = pick_language(texts)
            # Kanji alone may be either: Chinese only with characters Japanese does not have.
            sure = key != "ja" or _only_in(texts.get(own, ""), "gb18030", "shift_jis") >= 2
            if own in there and sure and _letters(there[own]) >= KEEP_LARGE * _letters(line):
                line = sorted(there[own], key=lambda w: w[1][0])
        out.append(line)
    return out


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
            wanted = _IS_CJK.search(word) if cjk else sum(ch.isalnum() for ch in word) >= 3 and word.isascii()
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
