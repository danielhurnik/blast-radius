"""The window itself is Tk's. A stand-in for it shows what is asked for and what becomes of the answer."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from pathlib import Path

import pytest

from blast_radius.errors import Conflict, Unavailable
from blast_radius.runtime.folder_dialog import ask_for_folder

_WINDOW = """
class Tk:
    def withdraw(self): pass
    def focus_force(self): pass
    def attributes(self, name, value): assert (name, value) == ("-topmost", True)
"""


@pytest.fixture
def choose(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[[str], object]:
    """Decides beforehand what somebody will choose."""
    stand_in = tmp_path / "tkinter"
    stand_in.mkdir()
    (stand_in / "__init__.py").write_text(_WINDOW, encoding="utf-8")
    chosen = tmp_path / "chosen"
    (stand_in / "filedialog.py").write_text(
        f"def askdirectory(**_): return open({str(chosen)!r}, encoding='utf-8').read()", encoding="utf-8"
    )
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    return lambda path: chosen.write_text(path, encoding="utf-8")


async def test_the_chosen_folder_is_written_as_this_system_writes_it(choose: Callable[[str], object]) -> None:
    choose("C:/code/můj projekt")
    assert await ask_for_folder() == str(Path("C:/code/můj projekt"))


async def test_closing_the_window_chooses_nothing(choose: Callable[[str], object]) -> None:
    choose("")
    assert await ask_for_folder() is None


async def test_there_is_only_one_window(choose: Callable[[str], object]) -> None:
    choose("C:/code")
    first = asyncio.create_task(ask_for_folder())
    await asyncio.sleep(0)
    with pytest.raises(Conflict, match="already open"):
        await ask_for_folder()
    assert await first == str(Path("C:/code"))


@pytest.mark.usefixtures("choose")
async def test_without_a_screen_the_path_can_still_be_typed() -> None:
    with pytest.raises(Unavailable, match="Type the path"):
        await ask_for_folder()
