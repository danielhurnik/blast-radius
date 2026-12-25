"""Who is asking.

There is no login, so this is a label for the audit log and not a protection: a program on this machine can pretend to
be a browser. What it does guarantee is that a decision made by a script or by the demo's autopilot is not written down
as a person's, because nobody has to remember to say so.
"""

from __future__ import annotations

import secrets
from typing import Annotated

from fastapi import Depends, Request

from blast_radius.api.autopilot import HEADER
from blast_radius.errors import BlastError
from blast_radius.models.domain import ActorKind


class NotTheAutopilot(BlastError):
    code = "not_the_autopilot"
    status = 403


def is_autopilot(request: Request) -> bool:
    """The demo command hands the same random token to its runner and to the server it starts."""
    shown = request.headers.get(HEADER)
    if shown is None:
        return False
    expected: str | None = request.app.state.autopilot_token
    if expected is None or not secrets.compare_digest(shown.encode(), expected.encode()):
        raise NotTheAutopilot("This request carries an autopilot token that this server did not issue.")
    return True


def _actor(request: Request) -> ActorKind:
    if is_autopilot(request):
        return "autopilot"
    # Browsers add this header themselves and do not let a page change it.
    return "human" if "sec-fetch-site" in request.headers else "cli"


Actor = Annotated[ActorKind, Depends(_actor)]


def _only_autopilot(request: Request) -> None:
    if not is_autopilot(request):
        raise NotTheAutopilot("Only the demo runner may do this.")


OnlyAutopilot = Depends(_only_autopilot)
