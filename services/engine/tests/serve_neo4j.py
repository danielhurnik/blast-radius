"""Keeps the test Neo4j running, so that repeated test runs do not wait for it to start.

    python -X utf8 -m tests.serve_neo4j

Stop it with Ctrl+C. The tests start their own when this is not running.
"""

from __future__ import annotations

import os
import sys

from blast_radius.paths import Paths
from blast_radius.runtime.java import find_java
from blast_radius.runtime.neo4j_server import Neo4jServer
from tests.conftest import ROOT, TEST_BOLT_PORT


def main() -> int:
    paths = Paths(ROOT)
    java = find_java(paths, os.environ.get("BLAST_JAVA_HOME"))
    server = Neo4jServer(
        paths.local / "test" / "neo4j", java_home=java.home, port=TEST_BOLT_PORT, dist=paths.neo4j / "dist"
    )
    server.prepare()
    process = server.start()
    print(f"Neo4j for tests: {server.uri}, pid {process.pid}, Java {java.version}", flush=True)
    try:
        return process.wait()
    except KeyboardInterrupt:
        server.stop()
        return 0


if __name__ == "__main__":
    sys.exit(main())
