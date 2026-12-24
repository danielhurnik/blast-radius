import sqlite3
from contextlib import contextmanager
from pathlib import Path

from larkspur import util

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"


def connect(path: str) -> sqlite3.Connection:
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def migrate(conn, directory: Path = MIGRATIONS_DIR) -> list[str]:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS schema_migrations"
        " (name TEXT PRIMARY KEY, applied_at TEXT NOT NULL)"
    )
    done = {row["name"] for row in many(conn, "SELECT name FROM schema_migrations")}
    applied = []
    for path in sorted(Path(directory).glob("*.sql")):
        if path.name in done:
            continue
        with transaction(conn):
            # executescript commits whatever is open, so the script has to open its own transaction
            conn.executescript("BEGIN;\n" + path.read_text(encoding="utf-8"))
            insert(conn, "schema_migrations", {"name": path.name, "applied_at": util.now()})
        applied.append(path.name)
    return applied


@contextmanager
def transaction(conn):
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    conn.commit()


def one(conn, sql: str, params=()) -> dict | None:
    row = conn.execute(sql, params).fetchone()
    return dict(row) if row is not None else None


def many(conn, sql: str, params=()) -> list[dict]:
    return [dict(row) for row in conn.execute(sql, params)]


def scalar(conn, sql: str, params=()):
    row = conn.execute(sql, params).fetchone()
    return row[0] if row is not None else None


def insert(conn, table: str, values: dict) -> int:
    columns = ", ".join(values)
    marks = ", ".join("?" for _ in values)
    cursor = conn.execute(
        f"INSERT INTO {table} ({columns}) VALUES ({marks})", tuple(values.values())
    )
    return cursor.lastrowid


def update(conn, table: str, row_id, values: dict) -> None:
    pairs = ", ".join(f"{column} = ?" for column in values)
    conn.execute(f"UPDATE {table} SET {pairs} WHERE id = ?", (*values.values(), row_id))


def page(conn, sql: str, params, limit: int, offset: int) -> tuple[list[dict], int]:
    total = scalar(conn, f"SELECT COUNT(*) FROM ({sql})", params)
    rows = many(conn, f"{sql} LIMIT ? OFFSET ?", (*params, limit, offset))
    return rows, total
