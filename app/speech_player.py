"""Speech for the selection toolbar, played by Windows (winmm MCI).

The page plays its own speech with an <audio> element, but the toolbar is used while the
page is hidden, and WebView2 refuses to play sound in a page nobody has clicked. One clip
at a time; a thread exists only while one is being made or played."""

from __future__ import annotations

import base64
import ctypes
import itertools
import logging
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger("flit")

POLL_S = 0.05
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
    def __init__(
        self,
        scratch_dir: Callable[[], Path],
        synthesize: Callable[[str], dict[str, Any]],
        play: Callable[[Path, threading.Event], None] = play_file,
    ) -> None:
        self._scratch_dir = scratch_dir
        self._synthesize = synthesize
        self._play = play
        self._lock = threading.Lock()
        self._stop: threading.Event | None = None

    def stop(self) -> None:
        with self._lock:
            stop, self._stop = self._stop, None
        if stop is not None:
            stop.set()

    def speak(self, text: str, on_end: Callable[[str | None], None]) -> None:
        """Replace whatever is playing with `text`. `on_end(error)` is called when the
        clip has ended or failed, not when it was stopped or replaced."""
        stop = threading.Event()
        with self._lock:
            previous, self._stop = self._stop, stop
        if previous is not None:
            previous.set()

        def _run() -> None:
            error: str | None = None
            path: Path | None = None
            try:
                made = self._synthesize(text)
                if stop.is_set():
                    return
                if not made.get("ok"):
                    raise RuntimeError(str(made.get("error") or "speech failed"))
                raw = base64.b64decode(str(made["dataUrl"]).split(",", 1)[1])
                path = self._scratch_dir() / f"speech_{next(_serial)}_{id(stop):x}.mp3"
                path.write_bytes(raw)
                self._play(path, stop)
            except Exception as exc:
                # The type only: a message may quote the text.
                log.warning("toolbar speech failed: %s", type(exc).__name__)
                error = str(exc) or "朗讀失敗"
            finally:
                if path is not None:
                    try:
                        path.unlink()
                    except OSError:
                        pass
                with self._lock:
                    if self._stop is stop:
                        self._stop = None
                if not stop.is_set():
                    on_end(error)

        threading.Thread(target=_run, daemon=True, name="ToolbarSpeech").start()
