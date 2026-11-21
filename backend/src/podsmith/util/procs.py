"""Process helpers: tree kill (Windows-aware) and creation flags."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys


def kill_tree(pid: int) -> None:
    if sys.platform == "win32":
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, check=False)
    else:  # pragma: no cover
        with contextlib.suppress(Exception):
            os.killpg(os.getpgid(pid), 9)


def creationflags() -> int:
    if sys.platform == "win32":
        return subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP
    return 0
