"""Looks at everything Blast Radius needs and says what to do about what is missing. It changes nothing."""

from __future__ import annotations

import platform
import shutil
import sys
from collections.abc import AsyncIterator, Iterator
from contextlib import suppress
from dataclasses import dataclass
from typing import Literal

import psutil

from blast_radius.errors import BlastError
from blast_radius.ollama import OllamaClient
from blast_radius.paths import Paths
from blast_radius.runtime import egress
from blast_radius.runtime.instance import Instance, running
from blast_radius.runtime.java import java_candidates
from blast_radius.runtime.leftovers import ours
from blast_radius.runtime.neo4j_server import VERSION, Neo4jServer
from blast_radius.runtime.ollama_server import find_ollama
from blast_radius.runtime.ports import is_free
from blast_radius.settings import LOOPBACK, Settings

_NEEDED_GB = 3


@dataclass(frozen=True, slots=True)
class Check:
    name: str
    state: Literal["ok", "warn", "fail"]
    detail: str
    fix: str = ""


async def examine(settings: Settings, paths: Paths) -> list[Check]:
    instance = running(paths)
    return [
        _python(),
        _java(settings, paths),
        _neo4j(paths),
        *[check async for check in _ollama(settings)],
        _page(paths),
        *_ports(settings, instance),
        _listeners(paths),
        _outgoing(),
        _disk(paths),
        _instance(instance),
    ]


def _python() -> Check:
    found = f"{platform.python_version()} in {sys.prefix}"
    if not sys.flags.utf8_mode:
        return Check("Python", "fail", f"{found}, not in UTF-8 mode", "start commands with `npm run`")
    return Check("Python", "ok", found)


def _java(settings: Settings, paths: Paths) -> Check:
    candidates = java_candidates(paths, settings.java_home)
    for candidate in candidates:
        if candidate.problem is None:
            return Check("Java", "ok", f"{candidate.version} in {candidate.home}")
    seen = "; ".join(f"{candidate.exe}: {candidate.problem}" for candidate in candidates) or "none was found"
    return Check("Java", "fail", seen, "install a 64-bit Java 17 or 21, or set BLAST_JAVA_HOME")


def _neo4j(paths: Paths) -> Check:
    if Neo4jServer(paths.neo4j, java_home=paths.jre, port=0).is_installed:
        return Check("Neo4j", "ok", f"Community {VERSION}")
    return Check("Neo4j", "fail", "not installed", "npm run setup")


async def _ollama(settings: Settings) -> AsyncIterator[Check]:
    async with OllamaClient(settings.ollama_url) as client:
        version = await client.version()
        if version is None:
            exe = find_ollama()
            if exe is None:
                yield Check("Ollama", "fail", "not installed", "get it from https://ollama.com/download")
            else:
                yield Check("Ollama", "ok", "installed; it is started when needed. Its models can only be checked then")
            return
        yield Check("Ollama", "ok", f"{version}, running")
        for name in (settings.chat_model, settings.embedding_model):
            try:
                model = await client.model(name)
                loaded = await client.placement(name)
            except BlastError as problem:
                yield Check("Model", "fail", problem.message, f"ollama pull {name}")
                continue
            if loaded is not None and loaded.gpu_percent < 100:
                where = f"only {loaded.gpu_percent}% of it is on the graphics card"
                yield Check("Model", "warn", f"{name}: {where}, so it is slow")
            else:
                yield Check("Model", "ok", f"{name}, {model.digest[:12]}")


def _page(paths: Paths) -> Check:
    if (paths.web_dist / "index.html").is_file():
        return Check("Web page", "ok", "built")
    return Check("Web page", "fail", "not built yet", "npm run setup")


def _ports(settings: Settings, instance: Instance | None) -> Iterator[Check]:
    used = {instance.api_port, instance.bolt_port} if instance else set()
    for name, port in (("the API", settings.api_port), ("Neo4j", settings.bolt_port)):
        if port in used:
            yield Check("Port", "ok", f"{port} for {name}, used by us")
        elif is_free(port):
            yield Check("Port", "ok", f"{port} for {name}, free")
        else:
            yield Check("Port", "warn", f"{port} for {name} is used by {_owner(port)}; the next free one is taken")


def _owner(port: int) -> str:
    with suppress(psutil.Error):
        for _, listening, pid in _open_ports():
            if listening == port and pid:
                return f"{psutil.Process(pid).name()} (process {pid})"
    return "something else, or reserved by Windows"


def _open_ports() -> list[tuple[str, int, int | None]]:
    """Address, port and process of everything that waits for connections."""
    return [
        (connection.laddr.ip, connection.laddr.port, connection.pid)
        for connection in psutil.net_connections("tcp")
        if connection.status == psutil.CONN_LISTEN and connection.laddr
    ]


def _listeners(paths: Paths) -> Check:
    processes = ours(paths)
    family = {process.pid for process in processes}
    for process in processes:
        with suppress(psutil.Error):
            family |= {child.pid for child in process.children(recursive=True)}
    listening = [(address, port) for address, port, pid in _open_ports() if pid in family]
    exposed = sorted({port for address, port in listening if address not in (LOOPBACK, "::1")})
    if exposed:
        found = ", ".join(map(str, exposed))
        return Check("Incoming", "fail", f"other computers can reach port {found}", "npm run stop")
    if not listening:
        return Check("Incoming", "ok", "we have no open port right now")
    return Check("Incoming", "ok", f"only this computer can reach our open ports ({len(listening)})")


def _outgoing() -> Check:
    if egress.is_on():
        return Check("Outgoing", "ok", "our processes refuse every connection that leaves this computer")
    return Check("Outgoing", "fail", "the guard is off", "start commands with `npm run`")


def _disk(paths: Paths) -> Check:
    free = shutil.disk_usage(paths.root).free / 1e9
    state: Literal["ok", "warn"] = "ok" if free > _NEEDED_GB else "warn"
    return Check("Disk", state, f"{free:.0f} GB free")


def _instance(instance: Instance | None) -> Check:
    return Check("Running", "ok", f"{instance.url}, process {instance.pid}" if instance else "not at the moment")
