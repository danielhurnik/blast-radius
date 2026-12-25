"""The guard that keeps every connection on this machine. The whole test suite runs with it on (see conftest)."""

from __future__ import annotations

import asyncio
import socket

import httpx
import pytest

from blast_radius.errors import NonLocalAddress
from blast_radius.runtime.egress import is_loopback, is_on, refuse_remote_connections

# 192.0.2.0/24 is reserved for documentation: nothing answers there even if a test got through.
ELSEWHERE = "192.0.2.1"


@pytest.mark.parametrize(
    "host", ["127.0.0.1", "127.8.8.8", "localhost", "LOCALHOST", "::1", "[::1]", "::ffff:127.0.0.1", b"127.0.0.1"]
)
def test_this_machine(host: object) -> None:
    assert is_loopback(host)


@pytest.mark.parametrize(
    "host",
    [
        "",
        "0.0.0.0",
        "::",
        "192.168.1.5",
        ELSEWHERE,
        "example.com",
        "localhost.example.com",
        "127.0.0.1.nip.io",
        "2130706433",
    ],
)
def test_another_machine(host: object) -> None:
    assert not is_loopback(host)


def test_the_guard_is_on_and_can_be_switched_on_twice() -> None:
    refuse_remote_connections()
    assert is_on()


def test_a_blocking_connection_is_refused() -> None:
    with socket.socket() as sock:
        sock.settimeout(0.5)
        with pytest.raises(NonLocalAddress):
            sock.connect((ELSEWHERE, 80))
        with pytest.raises(NonLocalAddress):
            sock.connect_ex((ELSEWHERE, 80))
        with pytest.raises(NonLocalAddress):
            sock.bind(("0.0.0.0", 45_871))
    with socket.socket(type=socket.SOCK_DGRAM) as sock, pytest.raises(NonLocalAddress):
        sock.sendto(b"x", (ELSEWHERE, 53))
    with pytest.raises(NonLocalAddress):
        socket.getaddrinfo("example.invalid", 443)


async def test_an_asyncio_connection_is_refused() -> None:
    """Fails if a later Python moves the method that the guard wraps."""
    with pytest.raises(NonLocalAddress):
        await asyncio.wait_for(asyncio.open_connection(ELSEWHERE, 80), 2)
    async with httpx.AsyncClient(trust_env=False, timeout=2) as client:
        for url in (f"http://{ELSEWHERE}/", "https://example.invalid/"):
            # httpx tries several addresses at once in a task group, which wraps whatever goes wrong inside it.
            with pytest.RaisesGroup(NonLocalAddress, allow_unwrapped=True, flatten_subgroups=True):
                await client.get(url)


async def test_connections_on_this_machine_still_work() -> None:
    async def answer(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        writer.write(await reader.readline())
        await writer.drain()
        writer.close()

    server = await asyncio.start_server(answer, "127.0.0.1", 0)
    async with server:
        port = server.sockets[0].getsockname()[1]
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(b"hello\n")
        assert await reader.readline() == b"hello\n"
        writer.close()
        await writer.wait_closed()
