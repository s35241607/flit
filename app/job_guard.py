"""A Windows Job Object around a Claude Code session with computer access.

Everything the session starts (the CLI, each PowerShell command, anything a command
launches) lives in one job:

* ending the job ends the whole tree at once: stop, clear, idle reclaim, a refused
  session, and Flit itself exiting or crashing (``KILL_ON_JOB_CLOSE``: the handle
  closes with the process);
* processes in it cannot read or write the clipboard, change system parameters or the
  display, switch desktops or sign the user out;
* it holds a bounded number of processes at a time.

The process starts suspended and joins the job before its first instruction runs, so
no child is created outside it. Measured on Windows 11: the CLI works normally inside
such a job, TerminateJobObject ends the tree including conhost, and GetClipboardData
fails with ERROR_ACCESS_DENIED inside it. Not a sandbox: files, network and the
registry are as open to it as to the user.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import subprocess
import threading
from typing import Any

CREATE_SUSPENDED = 0x00000004
MAX_PROCESSES = 128

_JobObjectBasicProcessIdList = 3
_JobObjectBasicUIRestrictions = 4
_JobObjectExtendedLimitInformation = 9
_LIMIT_ACTIVE_PROCESS = 0x00000008
_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
_UILIMIT_READCLIPBOARD = 0x00000002
_UILIMIT_WRITECLIPBOARD = 0x00000004
_UILIMIT_SYSTEMPARAMETERS = 0x00000008
_UILIMIT_DISPLAYSETTINGS = 0x00000010
_UILIMIT_DESKTOP = 0x00000040
_UILIMIT_EXITWINDOWS = 0x00000080
# Not HANDLES or GLOBALATOMS: programs a command opens (an editor, a viewer) need them.
UI_RESTRICTIONS = (
    _UILIMIT_READCLIPBOARD | _UILIMIT_WRITECLIPBOARD | _UILIMIT_SYSTEMPARAMETERS
    | _UILIMIT_DISPLAYSETTINGS | _UILIMIT_DESKTOP | _UILIMIT_EXITWINDOWS
)
_PROCESS_SET_QUOTA = 0x0100
_PROCESS_TERMINATE = 0x0001
_PROCESS_SUSPEND_RESUME = 0x0800


class _BasicLimit(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_longlong), ("PerJobUserTimeLimit", ctypes.c_longlong),
        ("LimitFlags", wt.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wt.DWORD),
        ("Affinity", ctypes.c_size_t), ("PriorityClass", wt.DWORD), ("SchedulingClass", wt.DWORD),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [(n, ctypes.c_ulonglong) for n in ("Read", "Write", "Other", "ReadBytes", "WriteBytes", "OtherBytes")]


class _ExtendedLimit(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimit), ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t), ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


class _PidList(ctypes.Structure):
    _fields_ = [("Assigned", wt.DWORD), ("InList", wt.DWORD), ("Pids", ctypes.c_size_t * 512)]


_k32: Any = None
_ntdll: Any = None


def _api() -> tuple[Any, Any]:
    global _k32, _ntdll
    if _k32 is None:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.CreateJobObjectW.restype = wt.HANDLE
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, wt.LPCWSTR]
        k32.SetInformationJobObject.restype = wt.BOOL
        k32.SetInformationJobObject.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD]
        k32.QueryInformationJobObject.restype = wt.BOOL
        k32.QueryInformationJobObject.argtypes = [
            wt.HANDLE, ctypes.c_int, ctypes.c_void_p, wt.DWORD, ctypes.POINTER(wt.DWORD),
        ]
        k32.AssignProcessToJobObject.restype = wt.BOOL
        k32.AssignProcessToJobObject.argtypes = [wt.HANDLE, wt.HANDLE]
        k32.TerminateJobObject.restype = wt.BOOL
        k32.TerminateJobObject.argtypes = [wt.HANDLE, wt.UINT]
        k32.CloseHandle.restype = wt.BOOL
        k32.CloseHandle.argtypes = [wt.HANDLE]
        k32.OpenProcess.restype = wt.HANDLE
        k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
        ntdll = ctypes.WinDLL("ntdll")
        # Resumes every thread of a process started with CREATE_SUSPENDED (subprocess
        # closes the main thread's handle, so ResumeThread is not available).
        ntdll.NtResumeProcess.restype = ctypes.c_long
        ntdll.NtResumeProcess.argtypes = [wt.HANDLE]
        _k32, _ntdll = k32, ntdll
    return _k32, _ntdll


class SessionJob:
    """One job per session. ``close()`` (idempotent) ends whatever is still in it."""

    def __init__(self, max_processes: int = MAX_PROCESSES) -> None:
        k32, _ = _api()
        handle = k32.CreateJobObjectW(None, None)
        if not handle:
            raise OSError(ctypes.get_last_error(), "CreateJobObject failed")
        self._handle: int | None = handle
        self._lock = threading.Lock()
        info = _ExtendedLimit()
        info.BasicLimitInformation.LimitFlags = _LIMIT_KILL_ON_JOB_CLOSE | _LIMIT_ACTIVE_PROCESS
        info.BasicLimitInformation.ActiveProcessLimit = max(1, int(max_processes))
        ui = wt.DWORD(UI_RESTRICTIONS)
        if not (
            k32.SetInformationJobObject(handle, _JobObjectExtendedLimitInformation, ctypes.byref(info), ctypes.sizeof(info))
            and k32.SetInformationJobObject(handle, _JobObjectBasicUIRestrictions, ctypes.byref(ui), ctypes.sizeof(ui))
        ):
            err = ctypes.get_last_error()
            self.close()
            raise OSError(err, "SetInformationJobObject failed")

    def adopt(self, proc: subprocess.Popen[Any]) -> None:
        """Put a process started with CREATE_SUSPENDED into the job, then let it run.
        Raises OSError (the caller kills the process) if either step fails."""
        k32, ntdll = _api()
        handle = getattr(proc, "_handle", None)
        owned = None
        if handle is None:
            owned = k32.OpenProcess(_PROCESS_SET_QUOTA | _PROCESS_TERMINATE | _PROCESS_SUSPEND_RESUME, False, proc.pid)
            if not owned:
                raise OSError(ctypes.get_last_error(), "OpenProcess failed")
            handle = owned
        try:
            with self._lock:
                job = self._handle
                if not job:
                    raise OSError(0, "Job object is closed")
                if not k32.AssignProcessToJobObject(job, int(handle)):
                    raise OSError(ctypes.get_last_error(), "AssignProcessToJobObject failed")
            status = ntdll.NtResumeProcess(int(handle))
            if status != 0:
                raise OSError(status & 0xFFFFFFFF, "NtResumeProcess failed")
        finally:
            if owned:
                k32.CloseHandle(owned)

    def pids(self) -> list[int]:
        k32, _ = _api()
        listing = _PidList()
        got = wt.DWORD(0)
        with self._lock:
            if not self._handle or not k32.QueryInformationJobObject(
                self._handle, _JobObjectBasicProcessIdList, ctypes.byref(listing), ctypes.sizeof(listing), ctypes.byref(got)
            ):
                return []
        return [int(listing.Pids[i]) for i in range(min(listing.InList, 512))]

    def terminate(self) -> None:
        k32, _ = _api()
        with self._lock:
            if self._handle:
                k32.TerminateJobObject(self._handle, 1)

    def close(self) -> None:
        k32, _ = _api()
        with self._lock:
            handle, self._handle = self._handle, None
        if handle:
            k32.CloseHandle(handle)

    def __del__(self) -> None:
        try:
            self.close()
        except Exception:
            pass

    @property
    def open(self) -> bool:
        return bool(self._handle)


def popen_in_job(cmd: list[str], job: SessionJob, creationflags: int = 0, **kwargs: Any) -> subprocess.Popen[Any]:
    """``subprocess.Popen`` whose process (and so every child) runs inside ``job``."""
    proc = subprocess.Popen(cmd, creationflags=creationflags | CREATE_SUSPENDED, **kwargs)
    try:
        job.adopt(proc)
    except Exception:
        try:
            proc.kill()
        except OSError:
            pass
        try:
            proc.wait(timeout=2)
        except Exception:
            pass
        for pipe in (proc.stdin, proc.stdout, proc.stderr):
            if pipe is not None:
                try:
                    pipe.close()
                except OSError:
                    pass
        raise
    return proc
