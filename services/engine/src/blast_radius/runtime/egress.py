"""Refuses every connection that would leave this machine.

"Everything stays local" is the first promise in the README, so it is enforced here and not left to good behaviour.
Every engine process switches this on before it does anything else, and the test suite runs under it. Child processes
(git, Neo4j, Ollama) are outside its reach; they are configured one by one where they are started.

Two parts are needed on Windows. Python reports blocking connections and name look-ups to audit hooks, but asyncio
connects through ``ConnectEx`` there, which reports nothing, so that one method is wrapped as well.
"""

from __future__ import annotations

import ipaddress
import socket
import sys
from typing import Any

from blast_radius.errors import NonLocalAddress

_NAMES = frozenset({"localhost", "ip6-localhost"})
_LOOK_UPS = frozenset({"socket.getaddrinfo", "socket.gethostbyname", "socket.gethostbyaddr"})
_INTERNET = (socket.AF_INET, socket.AF_INET6)

_on = False


def is_loopback(host: object) -> bool:
    """True for ``localhost``, 127.0.0.0/8 and ::1, however they are written. An empty name means every interface."""
    if isinstance(host, bytes | bytearray):
        host = bytes(host).decode("ascii", "replace")
    name = str(host).strip("[]").partition("%")[0].lower()
    if name in _NAMES:
        return True
    try:
        address = ipaddress.ip_address(name)
    except ValueError:
        return False
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address.is_loopback


def is_on() -> bool:
    return _on


def refuse_remote_connections() -> None:
    """Switch the guard on for the rest of this process. There is no way to switch it off again, on purpose."""
    global _on
    if _on:
        return
    _wrap_proactor()
    sys.addaudithook(_audit)
    _on = True


def _refuse(host: object, what: str) -> NonLocalAddress:
    return NonLocalAddress(f"Blast Radius refused to {what} {host}: it only talks to programs on this machine.")


def _check(family: int, address: Any) -> None:
    if family in _INTERNET and not is_loopback(address[0]):
        raise _refuse(address[0], "connect to")


def _audit(event: str, args: tuple[Any, ...]) -> None:
    # Python calls this for every import and every opened file too, so the common case has to be quick.
    if not event.startswith("socket."):
        return
    if event in ("socket.connect", "socket.sendto"):
        _check(args[0].family, args[1])
    elif event in _LOOK_UPS:
        if args[0] is not None and not is_loopback(args[0]):
            raise _refuse(args[0], "look up")
    elif event == "socket.bind" and args[0].family in _INTERNET:
        host, port = args[1][0], args[1][1]
        # Port 0 on every interface is what a client socket gets before it connects; nobody can reach it by number.
        if port and not is_loopback(host):
            raise _refuse(host or "every network interface", "listen on")


def _wrap_proactor() -> None:
    if sys.platform != "win32":
        return
    from asyncio import windows_events

    connect, sendto = windows_events.IocpProactor.connect, windows_events.IocpProactor.sendto

    def guarded_connect(self: Any, conn: socket.socket, address: Any) -> Any:
        _check(conn.family, address)
        return connect(self, conn, address)

    def guarded_sendto(self: Any, conn: socket.socket, buf: Any, flags: int = 0, addr: Any = None) -> Any:
        if addr is not None:
            _check(conn.family, addr)
        return sendto(self, conn, buf, flags, addr)

    windows_events.IocpProactor.connect = guarded_connect  # type: ignore[method-assign]
    windows_events.IocpProactor.sendto = guarded_sendto  # type: ignore[method-assign]
