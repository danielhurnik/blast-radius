from __future__ import annotations

import pytest

from blast_radius.graph.store import GraphWriter, Query

pytestmark = pytest.mark.neo4j


async def test_server_answers_and_schema_is_online(writer: GraphWriter) -> None:
    rows = await writer.write(Query("t", "", "SHOW INDEXES YIELD name, state RETURN name, state ORDER BY name"))
    assert {row["state"] for row in rows} == {"ONLINE"}
    assert {"file_repo", "symbol_repo_name", "chunk_repo", "snapshot_id"} <= {row["name"] for row in rows}
