"""Source code to facts: one function for every language that has a grammar here.

``parse`` never fails on what is in a file. The shape of its result and the way to follow a name are in ``records``.
"""

from __future__ import annotations

from blast_radius.ingest.parsers.javascript import parse_javascript
from blast_radius.ingest.parsers.python import parse_python
from blast_radius.ingest.parsers.records import ParsedFile


def parse(path: str, language: str, source: bytes) -> ParsedFile:
    """``language`` is one of ``filenames.CODE``."""
    lines = source.count(b"\n") + (source[-1:] not in (b"", b"\n"))
    file = ParsedFile(path, language, loc=lines)
    return parse_python(file, source) if language == "python" else parse_javascript(file, source)
