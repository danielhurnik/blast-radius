"""Free ports, found by trying them.

Looking for programs that listen is not enough: Windows can also refuse a port nobody uses, because it reserved the
range for something else.
"""

from __future__ import annotations

import socket
import sys

from blast_radius.errors import Unavailable
from blast_radius.settings import LOOPBACK

TRIES = 10


def is_free(port: int) -> bool:
    with socket.socket() as probe:
        if sys.platform == "win32":
            # Without this, Windows lets two programs share a port and gives each connection to either of them.
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind((LOOPBACK, port))
        except OSError:
            return False
    return True


def first_free(preferred: int) -> int:
    """``preferred``, or the next one that can be used."""
    for port in range(preferred, preferred + TRIES):
        if is_free(port):
            return port
    raise Unavailable(f"The ports {preferred} to {preferred + TRIES - 1} are all in use. Run `npm run doctor`.")
