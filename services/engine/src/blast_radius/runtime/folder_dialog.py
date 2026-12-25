"""Lets a person choose a folder in the window that every other program uses for it.

A web page never learns where a folder is, so the window is opened from here. It runs in a process of its own, because
a window needs the main thread of its process for as long as it is open.
"""

from __future__ import annotations

import asyncio
import subprocess
import sys

from blast_radius.errors import Conflict, Unavailable

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_open = asyncio.Lock()


async def ask_for_folder() -> str | None:
    """Waits until somebody has chosen. None if they have closed the window instead."""
    if _open.locked():
        raise Conflict("The window for choosing a folder is already open. It may be behind the browser.")
    async with _open:
        process = await asyncio.create_subprocess_exec(
            sys.executable,
            *("-X", "utf8", "-m", __name__),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            creationflags=_NO_WINDOW,
        )
        try:
            said, _ = await process.communicate()
        finally:
            if process.returncode is None:
                process.kill()
    if process.returncode != 0:
        raise Unavailable("This computer cannot show a window for choosing a folder. Type the path instead.")
    return said.decode().strip() or None


def _show() -> None:
    import tkinter
    from pathlib import Path
    from tkinter import filedialog

    root = tkinter.Tk()
    root.withdraw()
    root.attributes("-topmost", True)  # or it would open behind the browser
    root.focus_force()
    chosen = filedialog.askdirectory(parent=root, title="Choose a git repository", mustexist=True)
    print(Path(chosen) if chosen else "")


if __name__ == "__main__":
    _show()
