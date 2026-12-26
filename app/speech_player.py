"""Speech for the selection toolbar, played by Windows (winmm MCI).

The page plays its own speech with an <audio> element, but the toolbar is used while the
page is hidden, and WebView2 refuses to play sound in a page nobody has clicked. One clip
at a time; a thread exists only while one is being made or played."""

from __future__ import annotations

import ctypes
import itertools
import logging
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger("flit")

POLL_S = 0.05
AHEAD = 2  # parts made while one plays
_serial = itertools.count(1)


def _mci(command: str) -> str:
    """Run one MCI command; raises OSError with its code. Devices belong to the thread
    that opened them, so one thread opens, plays and closes a clip."""
    out = ctypes.create_unicode_buffer(128)
    code = ctypes.WinDLL("winmm").mciSendStringW(command, out, 128, None)
    if code:
        raise OSError(f"mci error {code & 0xFFFF}")
    return out.value


def play_file(path: Path, stop: threading.Event, volume: int | None = None) -> None:
    """Play an MP3 to its end or until `stop` is set."""
    alias = f"flitspeech{next(_serial)}"
    _mci(f'open "{path}" type mpegvideo alias {alias}')
    try:
        if volume is not None:
            _mci(f"setaudio {alias} volume to {int(volume)}")
        _mci(f"play {alias}")
        while not stop.wait(POLL_S):
            if _mci(f"status {alias} mode") != "playing":
                break
    finally:
        _mci(f"close {alias}")


class SpeechPlayer:
    """`plan(text)` cuts a text into (part, voice); `synthesize(part, voice)` makes the MP3
    of one. The first part plays as soon as it is there, while the next ones are made: a
    page of Chinese takes most of a minute as one clip. A known language and slow speech
    are passed on to them (`lang`, `slow`)."""

    def __init__(
        self,
        scratch_dir: Callable[[], Path],
        plan: Callable[..., list[tuple[str, str]]],
        synthesize: Callable[..., bytes],
        play: Callable[[Path, threading.Event], None] = play_file,
    ) -> None:
        self._scratch_dir = scratch_dir
        self._plan = plan
        self._synthesize = synthesize
        self._play = play
        self._lock = threading.Lock()
        self._stop: threading.Event | None = None

    def stop(self) -> None:
        with self._lock:
            stop, self._stop = self._stop, None
        if stop is not None:
            stop.set()

    def _make(self, part: tuple[str, str], slow: bool = False) -> Callable[[], bytes]:
        """Start making a part; the result waits for it, or raises what went wrong."""
        made: dict[str, Any] = {}

        def _run() -> None:
            try:
                made["audio"] = self._synthesize(*part, slow=True) if slow else self._synthesize(*part)
            except Exception as exc:
                made["error"] = exc

        thread = threading.Thread(target=_run, daemon=True, name="ToolbarSpeechMake")
        thread.start()

        def _result() -> bytes:
            thread.join()
            if "error" in made:
                raise made["error"]
            return made.get("audio", b"")

        return _result

    def speak(
        self, text: str, on_end: Callable[[str | None], None], lang: str = "", slow: bool = False
    ) -> None:
        """Replace whatever is playing with `text`. `on_end(error)` is called when it has
        ended or failed, not when it was stopped or replaced."""
        stop = threading.Event()
        with self._lock:
            previous, self._stop = self._stop, stop
        if previous is not None:
            previous.set()

        def _run() -> None:
            error: str | None = None
            t0, first, heard = time.perf_counter(), 0.0, 0
            try:
                parts = self._plan(text, lang) if lang else self._plan(text)
                coming: deque[Callable[[], bytes]] = deque()
                for i in range(len(parts)):
                    while len(coming) < 1 + AHEAD and i + len(coming) < len(parts):
                        coming.append(self._make(parts[i + len(coming)], slow))
                    audio = coming.popleft()()
                    if stop.is_set():
                        return
                    if not audio:
                        continue
                    first = first or time.perf_counter() - t0
                    path = self._scratch_dir() / f"speech_{next(_serial)}_{id(stop):x}.mp3"
                    try:
                        path.write_bytes(audio)
                        self._play(path, stop)
                    finally:
                        path.unlink(missing_ok=True)
                    if stop.is_set():
                        return
                    heard += 1
                if not heard:
                    raise RuntimeError("沒有可朗讀的文字")
                log.info("toolbar speech: %d parts, first after %.1fs", heard, first)
            except Exception as exc:
                # The type only: a message may quote the text.
                log.warning("toolbar speech failed: %s", type(exc).__name__)
                error = str(exc) or "朗讀失敗"
            finally:
                with self._lock:
                    if self._stop is stop:
                        self._stop = None
                if not stop.is_set():
                    on_end(error)

        threading.Thread(target=_run, daemon=True, name="ToolbarSpeech").start()
