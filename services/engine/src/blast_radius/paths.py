"""Where things live. Everything the project installs or writes is under ``<root>/.local`` and can be deleted."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

_MARKER = Path("tools") / "blast.mjs"


@dataclass(frozen=True, slots=True)
class Paths:
    root: Path

    @property
    def local(self) -> Path:
        return self.root / ".local"

    @property
    def data(self) -> Path:
        return self.local / "data"

    @property
    def database(self) -> Path:
        return self.data / "blast.db"

    @property
    def checkpoints(self) -> Path:
        return self.data / "checkpoints.db"

    @property
    def traces(self) -> Path:
        """Spans have a file of their own: they are written synchronously, from whichever thread ends a span."""
        return self.data / "traces.db"

    @property
    def logs(self) -> Path:
        return self.local / "logs"

    @property
    def run(self) -> Path:
        """Lock, effective ports, process records and setup stamps."""
        return self.local / "run"

    @property
    def downloads(self) -> Path:
        return self.local / "downloads"

    @property
    def neo4j(self) -> Path:
        return self.local / "neo4j"

    @property
    def neo4j_auth(self) -> Path:
        return self.neo4j / "auth.env"

    @property
    def jre(self) -> Path:
        return self.local / "jre"

    @property
    def demo_repo(self) -> Path:
        return self.local / "repos" / "ledger"

    @property
    def datasets(self) -> Path:
        """Bare clones of public repositories used by the independent evals."""
        return self.local / "datasets"

    @property
    def local_evals(self) -> Path:
        """Reports for private repositories. Never committed."""
        return self.local / "evals"

    @property
    def published_evals(self) -> Path:
        return self.root / "evals" / "results"

    @property
    def eval_datasets(self) -> Path:
        """Which public repositories and which of their commits the evals use. No code and no texts."""
        return self.root / "evals" / "datasets"

    @property
    def fixture(self) -> Path:
        return self.root / "fixtures" / "ledger"

    @property
    def web_dist(self) -> Path:
        return self.root / "apps" / "web" / "dist"

    def ensure(self) -> None:
        for folder in (self.data, self.logs, self.run, self.downloads):
            folder.mkdir(parents=True, exist_ok=True)


def find_root(start: Path | None = None) -> Path:
    """The project root: ``BLAST_ROOT`` if set, else the nearest parent that contains ``tools/blast.mjs``."""
    configured = os.environ.get("BLAST_ROOT")
    if configured:
        return Path(configured).resolve()
    for base in (start or Path(__file__).resolve(), Path.cwd()):
        for folder in (base, *base.parents):
            if (folder / _MARKER).is_file():
                return folder
    raise RuntimeError("Cannot find the Blast Radius folder. Start commands with `node tools/blast.mjs`.")
