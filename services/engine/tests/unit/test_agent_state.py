from __future__ import annotations

import json

from blast_radius.agent.state import dump, load
from blast_radius.models.domain import Evidence
from tests.rounding import EVIDENCE


def test_models_survive_the_way_through_plain_json() -> None:
    assert load(Evidence, json.loads(json.dumps(dump(EVIDENCE)))) == EVIDENCE
