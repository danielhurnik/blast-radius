"""The tickets of the demo repository, from ``fixtures/ledger/tickets``."""

from __future__ import annotations

import re

from blast_radius.models.api import DemoTicket
from blast_radius.paths import Paths

_FORMAT = re.compile(
    r"---\n(?P<head>.*?)\n---\n+## Plain\n+(?P<plain>.*?)\n+## Developer\n+(?P<developer>.*?)\n*\Z", re.DOTALL
)


def stage_tickets(paths: Paths) -> list[DemoTicket]:
    """Tickets that may be shown on a screen: only the ``dev`` split. The others are held out for the evals, and nobody
    should get used to their results before they are scored."""
    return [ticket for ticket, split in _read(paths) if split == "dev"]


def all_tickets(paths: Paths) -> dict[str, DemoTicket]:
    """By id. For the evals."""
    return {ticket.id: ticket for ticket, _ in _read(paths)}


def _read(paths: Paths) -> list[tuple[DemoTicket, str]]:
    tickets = []
    for file in sorted((paths.fixture / "tickets").glob("T*.md")):
        found = _FORMAT.match(file.read_text(encoding="utf-8"))
        if found is None:
            raise ValueError(f"{file.name} is not written the way tickets are.")
        head = dict(line.split(": ", 1) for line in found["head"].splitlines())
        ticket = DemoTicket(
            id=head["id"],
            title=head["title"],
            reporter=head["reporter"],
            plain=found["plain"],
            developer=found["developer"],
        )
        tickets.append((ticket, head["split"]))
    return tickets
