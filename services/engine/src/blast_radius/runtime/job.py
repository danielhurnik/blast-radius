"""Nothing we start may outlive us.

Closing the console window, or ending the process in the Task Manager, runs none of our clean-up code. A Windows job
object needs none: when its last handle is closed, which Windows does for every process that ends, however it ends,
everything in the job ends as well.

Each service is put into the job directly. Putting only ourselves into it and relying on inheritance does not work: the
children of a Python from the Microsoft Store do not inherit it. It would also end a browser that we have opened.
"""

from __future__ import annotations

import ctypes
import logging
import subprocess
import sys
from ctypes import wintypes
from functools import cache

_KILL_ON_JOB_CLOSE = 0x2000
_EXTENDED_LIMITS = 9

log = logging.getLogger(__name__)


class _BasicLimits(ctypes.Structure):
    _fields_ = (
        ("process_user_time", ctypes.c_int64),
        ("job_user_time", ctypes.c_int64),
        ("flags", wintypes.DWORD),
        ("minimum_working_set", ctypes.c_size_t),
        ("maximum_working_set", ctypes.c_size_t),
        ("active_processes", wintypes.DWORD),
        ("affinity", ctypes.c_size_t),
        ("priority_class", wintypes.DWORD),
        ("scheduling_class", wintypes.DWORD),
    )


class _ExtendedLimits(ctypes.Structure):
    _fields_ = (
        ("basic", _BasicLimits),
        ("io_counters", ctypes.c_uint64 * 6),
        ("process_memory", ctypes.c_size_t),
        ("job_memory", ctypes.c_size_t),
        ("peak_process_memory", ctypes.c_size_t),
        ("peak_job_memory", ctypes.c_size_t),
    )


def ends_with_us(process: subprocess.Popen[bytes]) -> subprocess.Popen[bytes]:
    """Tie a process, and everything it starts from now on, to the life of this one."""
    if sys.platform == "win32":
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
        handle = int(process._handle)  # type: ignore[attr-defined]  # there is no public name for it
        if not kernel.AssignProcessToJobObject(_job(), handle) and process.poll() is None:
            log.warning("Windows error %s: process %s may outlive us.", ctypes.get_last_error(), process.pid)
    return process


@cache
def _job() -> int:
    """The job is never closed on purpose. That happens when this process ends."""
    if sys.platform != "win32":
        raise NotImplementedError
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.CreateJobObjectW.argtypes = (wintypes.LPVOID, wintypes.LPCWSTR)
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD)
    limits = _ExtendedLimits()
    limits.basic.flags = _KILL_ON_JOB_CLOSE
    job = kernel.CreateJobObjectW(None, None)
    if not job or not kernel.SetInformationJobObject(
        job, _EXTENDED_LIMITS, ctypes.byref(limits), ctypes.sizeof(limits)
    ):
        raise ctypes.WinError(ctypes.get_last_error())
    return int(job)
