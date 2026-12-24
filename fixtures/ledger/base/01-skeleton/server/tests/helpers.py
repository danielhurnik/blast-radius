import sqlite3

from larkspur import db
from larkspur.config import Config, load_config


def make_conn() -> sqlite3.Connection:
    conn = db.connect(":memory:")
    db.migrate(conn)
    return conn


def make_config(**overrides) -> Config:
    config = load_config("development", environ={})
    config.set("database.path", ":memory:")
    for name, value in overrides.items():
        config.set(name.replace("__", "."), value)
    return config
