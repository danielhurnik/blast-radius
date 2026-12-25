from __future__ import annotations

import pytest

from blast_radius.agent.transitions import title_of


@pytest.mark.parametrize(
    ("ticket", "title"),
    [
        ("Payouts are a cent short\n\nMore about it.", "Payouts are a cent short"),
        ("\n\n## **Payouts** are short\n", "Payouts** are short"),
        (
            f"I sell in euros, version 1.5 at that. On 9 April I asked for money. {'More. ' * 20}",
            "I sell in euros, version 1.5 at that.",
        ),
        ("word " * 40, "word " * 19 + "word…"),
        ("x" * 300, "x" * 100 + "…"),
        ("---\n***", "---\n***"),
    ],
)
def test_a_run_is_named_after_the_beginning_of_its_ticket(ticket: str, title: str) -> None:
    assert title_of(ticket) == title
