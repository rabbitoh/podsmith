"""Exit the worker when its parent (the backend) disappears, so no orphan GPU processes remain."""

from __future__ import annotations

import os
import sys
import threading
import time


def _parent_alive(pid: int) -> bool:
    if sys.platform == "win32":
        import ctypes

        synchronize = 0x00100000
        kernel32 = ctypes.windll.kernel32  # type: ignore[attr-defined]
        handle = kernel32.OpenProcess(synchronize, False, pid)
        if not handle:
            return False
        try:
            return kernel32.WaitForSingleObject(handle, 0) == 0x102  # WAIT_TIMEOUT => still running
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def start(parent_pid: int | None, interval: float = 2.0) -> None:
    if not parent_pid:
        return

    def loop() -> None:
        while True:
            time.sleep(interval)
            if not _parent_alive(parent_pid):
                os._exit(0)

    threading.Thread(target=loop, name="parent-watchdog", daemon=True).start()
