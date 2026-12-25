"""Text in a picture of the screen, read on this machine by Windows' own OCR
(Windows.Media.Ocr): nothing leaves the computer.

The engine reads one language at a time, so a picture is read with each installed
language Flit knows and the reading that fits its own script is kept. It is quick
(20-160 ms each) but misreads small Chinese text, so it gives the original text at once
while the translation is made from the picture itself (screen_capture.py).
"""

from __future__ import annotations

import re
import threading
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
OCR_MAX_SIDE = 10000  # OcrEngine.MaxImageDimension

_CJK = r"\u2e80-\u303f\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af\uff00-\uffef"
_CJK_GAP = re.compile(rf"(?<=[{_CJK}])[ \t]+(?=[{_CJK}])")
_CJK_COMMA = re.compile(rf"(?<=[{_CJK}])[ \t]*,[ \t]*(?=[{_CJK}]|$)")
_KANA = re.compile(r"[\u3041-\u3096\u30a1-\u30fa]")
_HANGUL = re.compile(r"[\uac00-\ud7af]")
_HAN = re.compile(r"[\u4e00-\u9fff]")
_LATIN = re.compile(r"[A-Za-z]")

_lock = threading.Lock()
_winrt: dict[str, Any] | None = None


class OcrUnavailable(Exception):
    """This Windows has no OCR language Flit can use."""


def tidy_line(line: str) -> str:
    """The engine puts a space between any two Chinese / Japanese characters, and reads a
    full-width comma as an ASCII one."""
    line = _CJK_COMMA.sub("，", line)
    return _CJK_GAP.sub("", line).strip()


def pick_reading(readings: dict[str, str]) -> str:
    """The reading of the language the text is written in. Every engine returns something
    for any picture: only the Japanese one writes kana and only the Korean one Hangul,
    the Chinese one knows far more Han characters than the English one, which reads
    Latin text best (it never turns an "l" into a Han stroke)."""
    ja, ko = readings.get("ja", ""), readings.get("ko", "")
    zh, en = readings.get("zh", ""), readings.get("en", "")
    kana, ja_han = len(_KANA.findall(ja)), len(_HAN.findall(ja))
    if kana >= 2 and kana * 4 >= ja_han:
        return ja
    if len(_HANGUL.findall(ko)) >= 2:
        return ko
    han = len(_HAN.findall(zh))
    # A few Han characters beside much Latin text are misread letters or icons.
    if han >= 2 and han * 8 >= len(_LATIN.findall(en)):
        return zh
    return en or zh or ja or ko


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
    bitmap = winrt("Windows.Graphics.Imaging.SoftwareBitmap", "Windows.Graphics")
    extensions = asm.GetType("System.WindowsRuntimeSystemExtensions")
    buffers = asm.GetType("System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions")
    from System import Array  # type: ignore
    from System.Linq import Enumerable  # type: ignore
    import System  # type: ignore

    enumerable = clr.GetClrType(Enumerable)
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
        "to_array": method(enumerable, "ToArray", 1, generic=True).MakeGenericMethod(Array[System.Type]([line])),
        "lines": result.GetProperty("Lines"),
        "text": line.GetProperty("Text"),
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


def read_text(image: Image.Image) -> str:
    """The text in `image`, line by line ("" when there is none). Raises OcrUnavailable
    when Windows has none of the languages. Never call it on the UI thread."""
    import System  # type: ignore  # noqa: F401  (pythonnet is loaded by pywebview)
    from PIL import Image

    with _lock:
        rt = _load()
        from System import Array, Byte, Enum, Int32, Object  # type: ignore

        def call(method: Any, target: Any, *args: Any) -> Any:
            return method.Invoke(target, Array[Object](list(args)))

        scale = OCR_UPSCALE if max(image.size) * OCR_UPSCALE <= OCR_MAX_SIDE else 1
        img = image.convert("RGB")
        if scale != 1:
            img = img.resize((img.width * scale, img.height * scale), Image.Resampling.LANCZOS)
        img.thumbnail((OCR_MAX_SIDE, OCR_MAX_SIDE))
        # Bytes in Windows' order (BGRA).
        raw = img.convert("RGBA").tobytes("raw", "BGRA")
        buffer = call(rt["as_buffer"], None, Array[Byte](raw))
        bitmap = call(
            rt["copy"], None, buffer, Enum.Parse(rt["pixels"], "Bgra8"), Int32(img.width), Int32(img.height)
        )
        readings: dict[str, str] = {}
        for tags in OCR_LANGUAGES:
            engine = _engine_for(rt, tags)
            if engine is None:
                continue
            task = call(rt["as_task"], None, call(rt["recognize"], engine, bitmap))
            task.Wait()
            lines = call(rt["to_array"], None, rt["lines"].GetValue(task.Result))
            texts = [tidy_line(str(rt["text"].GetValue(line))) for line in lines]
            readings[tags[0][:2]] = "\n".join(t for t in texts if t)
        if not readings:
            raise OcrUnavailable("no language")
        return pick_reading(readings)
