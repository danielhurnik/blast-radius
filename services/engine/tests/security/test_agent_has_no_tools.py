"""Text from a ticket or a repository can talk to the model. These tests hold that the model has nothing to act with."""

from __future__ import annotations

import ast
from pathlib import Path

import blast_radius.agent
from blast_radius.ollama import OllamaClient

FORBIDDEN = {"subprocess", "shutil", "socket", "httpx", "requests", "urllib", "ctypes", "importlib", "pickle"}


def _files() -> list[Path]:
    return sorted(Path(blast_radius.agent.__file__).parent.glob("*.py"))


def test_no_step_of_the_agent_can_start_a_program_or_reach_the_network() -> None:
    assert len(_files()) > 10
    for file in _files():
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            names = [alias.name for alias in node.names] if isinstance(node, ast.Import) else []
            names += [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            assert not {name.partition(".")[0] for name in names} & FORBIDDEN, file.name


def test_no_step_of_the_agent_can_write_a_file_or_run_code() -> None:
    for file in _files():
        for node in ast.walk(ast.parse(file.read_text("utf-8"))):
            if isinstance(node, ast.Call):
                function = node.func.id if isinstance(node.func, ast.Name) else ""
                method = node.func.attr if isinstance(node.func, ast.Attribute) else ""
                assert function not in {"eval", "exec", "compile", "open"}, f"{file.name}:{node.lineno}"
                assert method not in {"write_text", "write_bytes", "unlink", "rmdir"}, f"{file.name}:{node.lineno}"


def test_the_model_is_never_offered_a_tool() -> None:
    source = Path(OllamaClient.__module__.replace(".", "/") + ".py")
    text = (Path(blast_radius.agent.__file__).parents[2] / source).read_text("utf-8")
    assert '"messages"' in text
    assert '"tools"' not in text
