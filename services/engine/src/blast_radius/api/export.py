"""Writes the OpenAPI document that the TypeScript types are generated from.

python -m blast_radius.api.export openapi.json
"""

from __future__ import annotations

import json
import sys
from contextlib import AbstractAsyncContextManager
from pathlib import Path

from blast_radius.api.app import create_app
from blast_radius.paths import Paths
from blast_radius.services import Services
from blast_radius.settings import Settings


def _nothing() -> AbstractAsyncContextManager[Services]:
    raise RuntimeError("The export does not start any service.")


def document() -> str:
    app = create_app(_nothing, settings=Settings(), paths=Paths(Path()))  # the document depends on neither
    return json.dumps(app.openapi(), indent=2, sort_keys=True, ensure_ascii=False) + "\n"


if __name__ == "__main__":
    Path(sys.argv[1]).write_text(document(), encoding="utf-8", newline="\n")
