"""Flit's launcher: what the Start menu shortcut, the login entry and launch.cmd run.

It holds the single-instance lock, starts app.py as a child and starts it again when it
crashes (the job Antigravity's sidecar manager did for the plugin build). It blocks in
the kernel while the app runs, so it costs no CPU.

- Exit code 0 (the tray's 結束 Flit) ends the launcher too.
- Any other exit restarts the app after a pause that doubles from 1 s up to 30 s.
- MAX_CRASHES exits within CRASH_WINDOW_S stop it, so a broken install cannot spin.
- No restart while Windows is shutting down or logging off.

A second launch only asks the running copy to show its window (--show) and exits.

It stays in memory as long as Flit runs, so it loads little: not `storage` (the settings,
default prompts) nor `logging.handlers` (sockets, pickle), 5 MB together.
"""

from __future__ import annotations

import ctypes
import logging
import subprocess
import sys
import time
from pathlib import Path

from brand import get_data_dir
from hotkey import SingleInstanceLock, signal_existing_instance

APP_DIR = Path(__file__).resolve().parent
APP_SCRIPT = APP_DIR / "app.py"
MAX_CRASHES = 5
CRASH_WINDOW_S = 120.0
FIRST_BACKOFF_S = 1.0
MAX_BACKOFF_S = 30.0
SM_SHUTTINGDOWN = 0x2000
MAX_LOG_BYTES = 200_000

log = logging.getLogger("flit.launcher")


def _setup_logging() -> None:
    path = get_data_dir() / "launcher.log"
    # A few lines a start: looking at the size once, here, is enough.
    try:
        if path.stat().st_size > MAX_LOG_BYTES:
            path.replace(path.with_name("launcher.log.1"))
    except OSError:
        pass
    handler = logging.FileHandler(str(path), encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s [%(levelname)s] %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    log.propagate = False


def _shutting_down() -> bool:
    try:
        return bool(ctypes.windll.user32.GetSystemMetrics(SM_SHUTTINGDOWN))
    except (AttributeError, OSError):
        return False


class RestartPolicy:
    """Decides, after each unexpected exit, whether to restart and how long to wait."""

    def __init__(self, max_crashes: int = MAX_CRASHES, window_s: float = CRASH_WINDOW_S) -> None:
        self.max_crashes = max_crashes
        self.window_s = window_s
        self._crashes: list[float] = []

    def next_delay(self, now: float) -> float | None:
        """Seconds to wait before the next start, or None to give up."""
        self._crashes = [t for t in self._crashes if now - t < self.window_s]
        self._crashes.append(now)
        if len(self._crashes) >= self.max_crashes:
            return None
        return min(MAX_BACKOFF_S, FIRST_BACKOFF_S * 2 ** (len(self._crashes) - 1))


def run_supervised(show_first: bool) -> int:
    policy = RestartPolicy()
    show = show_first
    while True:
        args = [sys.executable, str(APP_SCRIPT), "--supervised"] + (["--show"] if show else [])
        show = False
        started = time.monotonic()
        try:
            code = subprocess.Popen(args, cwd=str(APP_DIR)).wait()
        except OSError:
            log.exception("could not start %s", APP_SCRIPT.name)
            return 1
        ran = time.monotonic() - started
        if code == 0:
            log.info("app exited normally after %.0f s", ran)
            return 0
        if _shutting_down():
            log.info("app ended (code %s) while Windows shuts down: not restarting", code)
            return 0
        delay = policy.next_delay(time.monotonic())
        if delay is None:
            log.error("app exited with code %s %d times within %.0f s: giving up", code, policy.max_crashes, policy.window_s)
            return 1
        log.warning("app exited with code %s after %.0f s: restarting in %.0f s", code, ran, delay)
        time.sleep(delay)


def main() -> None:
    lock = SingleInstanceLock()
    if not lock.acquire():
        signal_existing_instance()
        return
    _setup_logging()
    try:
        sys.exit(run_supervised(show_first="--show" in sys.argv))
    finally:
        lock.release()


if __name__ == "__main__":
    main()
