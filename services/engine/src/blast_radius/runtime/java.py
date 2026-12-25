"""Finds a Java that Neo4j 5.26 can run on.

``java`` on PATH is no answer: an old Java 8 is often first there, and Neo4j then dies with a class version error. Every
candidate is asked for its version on each start, because JRE updates rename their folder.
"""

from __future__ import annotations

import os
import re
import subprocess
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path

from blast_radius.errors import Unavailable
from blast_radius.paths import Paths

SUPPORTED = (17, 21)
_EXE = "java.exe" if os.name == "nt" else "java"
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass(frozen=True, slots=True)
class JavaCandidate:
    exe: Path
    source: str
    version: str | None
    problem: str | None
    """Why it cannot be used, or None."""

    @property
    def home(self) -> Path:
        return self.exe.parent.parent


def _places(paths: Paths, configured: str | None, env: Mapping[str, str]) -> Iterator[tuple[str, Path]]:
    if configured:
        yield "BLAST_JAVA_HOME", Path(configured) / "bin" / _EXE
    if paths.jre.is_dir():
        yield from ((".local/jre", home / "bin" / _EXE) for home in sorted(paths.jre.iterdir()))
    if env.get("JAVA_HOME"):
        yield "JAVA_HOME", Path(env["JAVA_HOME"]) / "bin" / _EXE
    for folder in env.get("PATH", "").split(os.pathsep):
        if folder:
            yield "PATH", Path(folder) / _EXE
    for base in dict.fromkeys(filter(None, (env.get("ProgramFiles"), env.get("ProgramW6432")))):
        for vendor in ("Eclipse Adoptium", "Zulu", "Microsoft", "Java", "Amazon Corretto", "BellSoft"):
            root = Path(base) / vendor
            if root.is_dir():
                yield from ((vendor, home / "bin" / _EXE) for home in sorted(root.iterdir(), reverse=True))


def java_candidates(paths: Paths, configured: str | None, env: Mapping[str, str] | None = None) -> list[JavaCandidate]:
    """Every Java on this machine in order of preference, each with its version or the reason it is unusable."""
    seen: set[Path] = set()
    found = []
    for source, exe in _places(paths, configured, os.environ if env is None else env):
        if not exe.is_file():
            if source == "BLAST_JAVA_HOME":
                found.append(JavaCandidate(exe, source, None, "there is no java in this folder"))
            continue
        real = exe.resolve()
        if real not in seen:
            seen.add(real)
            found.append(_probe(exe, source))
    return found


def _probe(exe: Path, source: str) -> JavaCandidate:
    try:
        done = subprocess.run(
            [str(exe), "-XshowSettings:properties", "-version"],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            timeout=15,
            stdin=subprocess.DEVNULL,
            creationflags=_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return JavaCandidate(exe, source, None, f"does not run ({type(error).__name__})")
    facts = dict(re.findall(r"^\s*(java\.version|os\.arch) = (.+?)\s*$", done.stderr + done.stdout, re.MULTILINE))
    version = facts.get("java.version")
    if version is None:
        return JavaCandidate(exe, source, None, "did not say which version it is")
    parts = version.split(".")
    major = int(re.sub(r"\D.*", "", parts[1] if parts[0] == "1" and len(parts) > 1 else parts[0]) or 0)
    if major not in SUPPORTED:
        return JavaCandidate(exe, source, version, f"Neo4j needs Java {' or '.join(map(str, SUPPORTED))}")
    if facts.get("os.arch") not in ("amd64", "x86_64", "aarch64"):
        return JavaCandidate(exe, source, version, f"it is a {facts.get('os.arch')} build, not 64-bit")
    return JavaCandidate(exe, source, version, None)


def find_java(paths: Paths, configured: str | None) -> JavaCandidate:
    candidates = java_candidates(paths, configured)
    for candidate in candidates:
        if candidate.problem is None:
            return candidate
    seen = "; ".join(f"{c.exe} ({c.version or 'unknown'}): {c.problem}" for c in candidates) or "none was found"
    raise Unavailable(
        f"Neo4j needs a 64-bit Java 17 or 21. Looked at: {seen}. Install one, or point BLAST_JAVA_HOME at its folder."
    )
