"""Only the tickets of the dev split may reach a screen."""

from __future__ import annotations

from pathlib import Path

import pytest

from blast_radius.demo.tickets import all_tickets, stage_tickets
from blast_radius.paths import Paths, find_root


@pytest.fixture
def paths() -> Paths:
    return Paths(find_root())


def test_the_stage_knows_nothing_of_the_tickets_that_are_held_out(paths: Paths) -> None:
    shown = [ticket.id for ticket in stage_tickets(paths)]
    assert shown == ["T01", "T02", "T03", "T06", "T10", "T13", "T14", "T16"]
    assert len(all_tickets(paths)) == 28


def test_tickets_have_two_wordings_and_no_leftovers_of_their_format(paths: Paths) -> None:
    for ticket in all_tickets(paths).values():
        assert ticket.plain != ticket.developer
        for text in (ticket.plain, ticket.developer):
            assert len(text) > 40
            assert "## " not in text
            assert "---" not in text


def test_a_ticket_in_another_format_is_an_error(tmp_path: Path) -> None:
    folder = Paths(tmp_path).fixture / "tickets"
    folder.mkdir(parents=True)
    (folder / "T01-odd.md").write_text("Just text", encoding="utf-8")
    with pytest.raises(ValueError, match=r"T01-odd\.md"):
        stage_tickets(Paths(tmp_path))
