"""What the page shows while the autopilot drives. The demo runner itself is another process (``demo/``)."""

from __future__ import annotations

from blast_radius.models.api import DemoState, DemoUpdate


class DemoBoard:
    """Kept in memory only: after a restart of the API the runner simply sends its state again."""

    def __init__(self) -> None:
        self.state = DemoState(active=False)

    def update(self, news: DemoUpdate) -> DemoState:
        """The answer tells the runner whether somebody has taken over in the meantime."""
        self.state = DemoState(
            active=not (news.finished or self.state.taken_over),
            beat=news.beat,
            caption=news.caption,
            run_id=news.run_id,
            show=news.show,
            taken_over=self.state.taken_over,
        )
        return self.state

    def take_over(self) -> DemoState:
        self.state = self.state.model_copy(update={"active": False, "taken_over": True})
        return self.state
