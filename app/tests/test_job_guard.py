"""job_guard: a session's process tree ends with its job, and cannot use the clipboard.
Windows only. Nothing here reads clipboard content: the child prints a status code."""

from __future__ import annotations

import ctypes
import subprocess
import sys
import time

import pytest

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Job Objects are Windows only")

import job_guard  # noqa: E402

# The real interpreter: a venv's python.exe can be a launcher that starts it as a child,
# which a one-process job would refuse.
PYTHON = getattr(sys, "_base_executable", "") or sys.executable

NO_WINDOW = 0x08000000

# A parent that starts one sleeping child and then sleeps itself.
TREE = (
    "import subprocess, sys, time\n"
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "print('started', flush=True)\n"
    "time.sleep(60)\n"
)

CLIPBOARD = (
    "import ctypes\n"
    "u = ctypes.WinDLL('user32', use_last_error=True)\n"
    "u.OpenClipboard.argtypes = [ctypes.c_void_p]\n"
    "u.GetClipboardData.restype = ctypes.c_void_p\n"
    "u.GetClipboardData.argtypes = [ctypes.c_uint]\n"
    "opened = u.OpenClipboard(None)\n"
    "data = u.GetClipboardData(13) if opened else None\n"
    "err = ctypes.get_last_error()\n"
    "if opened: u.CloseClipboard()\n"
    "print('opened=%d data=%d err=%d' % (bool(opened), bool(data), err), flush=True)\n"
)


class _Watched:
    """The processes themselves, opened while they run: a list of ids would count another
    program that was given one of them since."""

    def __init__(self, pids: list[int]) -> None:
        self._k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self._k32.OpenProcess.restype = ctypes.c_void_p
        self._k32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        self._k32.CloseHandle.argtypes = [ctypes.c_void_p]
        self._handles = [self._k32.OpenProcess(0x00100000, False, pid) for pid in pids]  # SYNCHRONIZE
        assert self._handles and all(self._handles)

    def all_end(self, seconds: float) -> bool:
        ended = [self._k32.WaitForSingleObject(h, int(seconds * 1000)) == 0 for h in self._handles]
        for h in self._handles:
            self._k32.CloseHandle(h)
        return all(ended)


def test_whole_tree_ends_with_the_job() -> None:
    job = job_guard.SessionJob()
    proc = job_guard.popen_in_job(
        [PYTHON, "-c", TREE], job, creationflags=NO_WINDOW, stdout=subprocess.PIPE, text=True,
    )
    try:
        assert proc.stdout is not None and proc.stdout.readline().strip() == "started"
        deadline = time.monotonic() + 5
        while len(job.pids()) < 2 and time.monotonic() < deadline:
            time.sleep(0.05)
        pids = job.pids()
        assert proc.pid in pids and len(pids) >= 2
        tree = _Watched(pids)
        job.terminate()
        assert tree.all_end(5)
    finally:
        job.close()
        if proc.poll() is None:
            proc.kill()


def test_closing_the_handle_ends_the_tree() -> None:
    job = job_guard.SessionJob()
    proc = job_guard.popen_in_job(
        [PYTHON, "-c", TREE], job, creationflags=NO_WINDOW, stdout=subprocess.PIPE, text=True,
    )
    assert proc.stdout is not None and proc.stdout.readline().strip() == "started"
    tree = _Watched(job.pids())
    job.close()
    job.close()  # idempotent
    assert tree.all_end(5) and not job.open


def test_clipboard_is_out_of_reach() -> None:
    job = job_guard.SessionJob()
    try:
        proc = job_guard.popen_in_job(
            [PYTHON, "-c", CLIPBOARD], job, creationflags=NO_WINDOW, stdout=subprocess.PIPE, text=True,
        )
        out, _ = proc.communicate(timeout=20)
    finally:
        job.close()
    assert "data=0" in out and "err=5" in out, out  # ERROR_ACCESS_DENIED


def test_process_limit() -> None:
    job = job_guard.SessionJob(max_processes=1)
    try:
        proc = job_guard.popen_in_job(
            [PYTHON, "-c",
             "import subprocess, sys\n"
             "try:\n"
             "    subprocess.run([sys.executable, '-c', 'pass'], timeout=10)\n"
             "    print('spawned')\n"
             "except OSError:\n"
             "    print('refused')\n"],
            job, creationflags=NO_WINDOW, stdout=subprocess.PIPE, text=True,
        )
        out, _ = proc.communicate(timeout=20)
    finally:
        job.close()
    assert out.strip() == "refused"


def test_failed_adoption_kills_the_process() -> None:
    job = job_guard.SessionJob()
    job.close()  # a closed job refuses every process
    with pytest.raises(OSError):
        job_guard.popen_in_job([PYTHON, "-c", "import time; time.sleep(30)"], job, creationflags=NO_WINDOW)
