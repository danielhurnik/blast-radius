"""The doctor reports what is missing together with the command that helps, and does not change anything."""

from __future__ import annotations

import os
import socket
from pathlib import Path

import psutil
import pytest

from blast_radius.paths import Paths
from blast_radius.runtime import doctor
from blast_radius.settings import Settings


@pytest.fixture
def paths(tmp_path: Path) -> Paths:
    return Paths(tmp_path)


async def test_an_empty_folder_needs_a_setup(paths: Paths) -> None:
    checks = {check.name: check for check in await doctor.examine(Settings(), paths)}
    for name in ("Neo4j", "Web page"):
        assert (checks[name].state, checks[name].fix) == ("fail", "npm run setup")
    assert checks["Incoming"].detail == "we have no open port right now"
    assert checks["Running"].detail == "not at the moment"
    assert list(paths.root.iterdir()) == []


async def test_a_port_that_somebody_else_uses_is_named_with_its_owner(paths: Paths) -> None:
    with socket.create_server(("127.0.0.1", 0)) as other:
        port = other.getsockname()[1]
        checks = await doctor.examine(Settings(api_port=port), paths)
    found = next(check for check in checks if check.name == "Port" and str(port) in check.detail)
    assert found.state == "warn"
    assert f"(process {os.getpid()})" in found.detail


@pytest.mark.parametrize(("address", "state"), [("127.0.0.1", "ok"), ("0.0.0.0", "fail")])
def test_a_port_that_other_computers_can_reach_is_a_failure(
    paths: Paths, monkeypatch: pytest.MonkeyPatch, address: str, state: str
) -> None:
    monkeypatch.setattr(doctor, "ours", lambda _: [psutil.Process()])
    monkeypatch.setattr(doctor, "_open_ports", lambda: [(address, 8787, os.getpid()), ("0.0.0.0", 445, 4)])
    check = doctor._listeners(paths)
    assert check.state == state
    assert ("8787" in check.detail) == (state == "fail")
    assert "445" not in check.detail
