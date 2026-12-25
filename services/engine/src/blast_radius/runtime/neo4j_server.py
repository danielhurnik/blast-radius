"""Runs Neo4j Community as a child process, entirely inside ``.local/neo4j``.

The database is a derived store: everything in it can be rebuilt from git and SQLite. So there is one repair for every
bad state, :meth:`Neo4jServer.reset`, and no attempt to nurse a damaged store back to health.

    .local/neo4j/dist/        the unpacked download, never edited
    .local/neo4j/instance/    what Neo4j calls its home: conf, data, logs
    .local/neo4j/auth.env     the generated password

The server's JVM is started directly. Neo4j's own launcher puts a second JVM in front of it, and killing that one leaves
the real server running with its port and its store lock.
"""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import time
from pathlib import Path

from blast_radius.errors import Unavailable
from blast_radius.runtime.job import ends_with_us

VERSION = "5.26.35"

_JVM_FLAGS = (
    "-XX:+UseG1GC",
    "-XX:-OmitStackTraceInFastThrow",
    "-XX:+UnlockExperimentalVMOptions",
    "-XX:+TrustFinalNonStaticFields",
    "-XX:+DisableExplicitGC",
    "-Djdk.nio.maxCachedBufferSize=1024",
    "-Dio.netty.tryReflectionSetAccessible=true",
    "-XX:+ExitOnOutOfMemoryError",
    "-Djdk.tls.ephemeralDHKeySize=2048",
    "-Djdk.tls.rejectClientInitiatedRenegotiation=true",
    "-XX:FlightRecorderOptions=stackdepth=256",
    "-XX:+UnlockDiagnosticVMOptions",
    "-XX:+DebugNonSafepoints",
    "--add-opens=java.base/java.nio=ALL-UNNAMED",
    "--add-opens=java.base/java.io=ALL-UNNAMED",
    "--add-opens=java.base/sun.nio.ch=ALL-UNNAMED",
    "--enable-native-access=ALL-UNNAMED",
    "-Dlog4j2.disable.jmx=true",
    "-Dlog4j.layout.jsonTemplate.maxStringLength=32768",
)
_HEAP = ("512m", "1g")

# ASCII only and without a single path outside the instance folder: Neo4j reads this file as ISO-8859-1 and swallows
# backslashes, so a project path with a diacritic in it would silently become a different folder.
_CONF = """\
# Written by Blast Radius on every start. Changes made here are lost.
server.default_listen_address=127.0.0.1
server.default_advertised_address=127.0.0.1
server.bolt.enabled=true
server.bolt.tls_level=DISABLED
server.bolt.listen_address=127.0.0.1:{port}
server.bolt.advertised_address=127.0.0.1:{port}
server.http.enabled=false
server.https.enabled=false

# Nothing is reported to anyone.
dbms.usage_report.enabled=false
internal.dbms.usage_report.udc_network_enabled=false
client.allow_telemetry=false
server.bolt.telemetry.enabled=false
browser.remote_content_hostname_whitelist=localhost

# Cypher can neither fetch URLs nor read files.
dbms.security.allow_csv_import_from_file_urls=false
internal.dbms.cypher_ip_blocklist=0.0.0.0/0,::/0
server.directories.import=import
dbms.security.auth_enabled=true

server.memory.heap.initial_size={heap_min}
server.memory.heap.max_size={heap_max}
server.memory.pagecache.size=512m
db.tx_log.rotation.size=32m
db.tx_log.rotation.retention_policy=keep_none
db.checkpoint.interval.time=5m

# The server is started without Neo4j's launcher, so these are also on its command line.
{jvm}
"""

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_LOG_LIMIT = 5_000_000


class Neo4jServer:
    def __init__(self, home: Path, *, java_home: Path, port: int, dist: Path | None = None) -> None:
        """``dist`` is the unpacked download, ``home/dist`` unless a test server borrows the one of the project."""
        self.home = home
        self.dist = dist or home / "dist"
        self.port = port
        self._java_home = java_home
        self._java = java_home / "bin" / ("java.exe" if os.name == "nt" else "java")
        self.process: subprocess.Popen[bytes] | None = None

    @property
    def uri(self) -> str:
        return f"bolt://127.0.0.1:{self.port}"

    @property
    def instance(self) -> Path:
        return self.home / "instance"

    @property
    def console_log(self) -> Path:
        return self.instance / "logs" / "console.log"

    @property
    def is_installed(self) -> bool:
        return any((self.dist / "lib").glob(f"neo4j-server-{VERSION}*.jar"))

    # -- preparation --------------------------------------------------------------------------------------------------

    def prepare(self) -> str:
        """Write the configuration, make sure there is a password, and return it. Safe to call on every start."""
        if not self.is_installed:
            raise Unavailable(f"Neo4j {VERSION} is not installed yet. Run `npm run setup` first.")
        for folder in ("conf", "import", "logs"):
            (self.instance / folder).mkdir(parents=True, exist_ok=True)
        conf = _CONF.format(
            port=self.port,
            heap_min=_HEAP[0],
            heap_max=_HEAP[1],
            jvm="\n".join(f"server.jvm.additional={flag}" for flag in _JVM_FLAGS),
        )
        (self.instance / "conf" / "neo4j.conf").write_text(conf, encoding="ascii", newline="\n")
        password = self._read_password()
        if password is None or not self._has_credentials():
            # Password and store belong together. If either is missing, start both afresh.
            self._delete_store()
            password = secrets.token_hex(16)
            self._admin("dbms", "set-initial-password", password)
            self._auth_file.write_text(
                f"# Generated. Neo4j listens on this machine only.\nNEO4J_USER=neo4j\nNEO4J_PASSWORD={password}\n",
                encoding="ascii",
                newline="\n",
            )
        return password

    @property
    def _auth_file(self) -> Path:
        return self.home / "auth.env"

    def _read_password(self) -> str | None:
        return read_password(self._auth_file)

    def _has_credentials(self) -> bool:
        return (self.instance / "data" / "dbms" / "auth.ini").is_file()

    def _delete_store(self) -> None:
        data = self.instance / "data"
        for attempt in range(20):
            try:
                if data.exists():
                    shutil.rmtree(data)
                return
            except OSError:
                # Windows keeps files of a process that was just killed locked for a moment.
                if attempt == 19:
                    raise
                time.sleep(0.25)

    def _admin(self, *args: str) -> None:
        # Without NEO4J_HOME the tool takes the parent of the current folder as home; that way no path is ever passed.
        conf = self.instance / "conf"
        done = subprocess.run(
            [str(self._java), "-cp", self._libraries(conf), "org.neo4j.server.startup.Neo4jAdminCommand", *args],
            cwd=conf,
            env=self._environment(),
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=180,
            creationflags=_NO_WINDOW,
        )
        if done.returncode != 0:
            detail = (done.stderr or done.stdout).decode("utf-8", "replace").strip()[-500:]
            raise Unavailable(f"neo4j-admin {args[0]} {args[1]} failed with code {done.returncode}: {detail}")

    def _libraries(self, cwd: Path) -> str:
        """Class path entry relative to ``cwd``, so that special characters in the project path cannot matter."""
        return os.path.join(os.path.relpath(self.dist / "lib", cwd), "*")

    def _environment(self) -> dict[str, str]:
        drop = {"JAVA_HOME", "NEO4J_HOME", "NEO4J_CONF", "JAVA_OPTS", "JAVA_TOOL_OPTIONS", "HEAP_SIZE"}
        env = {name: value for name, value in os.environ.items() if name.upper() not in drop}
        env["JAVA_HOME"] = str(self._java_home)
        return env

    # -- running ------------------------------------------------------------------------------------------------------

    def start(self) -> subprocess.Popen[bytes]:
        """Launch the server. It is ready once an authenticated query works, not when this returns."""
        if self.process is not None and self.process.poll() is None:
            raise RuntimeError("Neo4j is already running")
        log = self.console_log
        if log.exists() and log.stat().st_size > _LOG_LIMIT:
            log.unlink()
        command = [
            str(self._java),
            "-cp",
            os.pathsep.join((os.path.join("instance", "conf", "*"), self._libraries(self.home))),
            *_JVM_FLAGS,
            "-Dfile.encoding=UTF-8",
            f"-Xms{_HEAP[0]}",
            f"-Xmx{_HEAP[1]}",
            "org.neo4j.server.CommunityEntryPoint",
            "--home-dir=instance",
            f"--config-dir={os.path.join('instance', 'conf')}",
            "--console-mode",
        ]
        with log.open("ab") as output:
            self.process = ends_with_us(
                subprocess.Popen(
                    command,
                    cwd=self.home,
                    env=self._environment(),
                    stdin=subprocess.DEVNULL,
                    stdout=output,
                    stderr=subprocess.STDOUT,
                    creationflags=_NO_WINDOW,
                )
            )
        return self.process

    def exit_code(self) -> int | None:
        return self.process.poll() if self.process is not None else None

    def stop(self) -> None:
        """End the server. Committed data survives; Neo4j replays its log on the next start."""
        if self.process is None:
            return
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait(timeout=20)
        self.process = None

    def reset(self) -> str:
        """The one repair: forget the store and the password, and start from an empty database."""
        self.stop()
        self._delete_store()
        self._auth_file.unlink(missing_ok=True)
        return self.prepare()

    def last_log_lines(self, count: int = 40) -> str:
        try:
            return "\n".join(self.console_log.read_text(encoding="utf-8", errors="replace").splitlines()[-count:])
        except FileNotFoundError:
            return ""


def read_password(auth_file: Path) -> str | None:
    try:
        lines = auth_file.read_text(encoding="ascii").splitlines()
    except FileNotFoundError:
        return None
    for line in lines:
        name, _, value = line.partition("=")
        if name.strip() == "NEO4J_PASSWORD" and value.strip():
            return value.strip()
    return None
