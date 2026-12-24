"""Scheduled jobs by name.

The schedules are in the config under `jobs.schedule`, with the same names. Cron calls the
command line's `run-due` every five minutes and `due` decides what is run.
"""

import logging
import re
from collections.abc import Callable

from larkspur import db, util
from larkspur.errors import ConfigError, NotFound
from larkspur.jobs import delivery, nightly
from larkspur.services import notify

log = logging.getLogger(__name__)

JOBS: dict[str, Callable] = {
    "expire-holds": nightly.expire_holds,
    "close-statements": nightly.close_statements,
    "prune-sessions": nightly.prune_sessions,
    "build-payout-batches": nightly.make_batches,
    "push-webhooks": delivery.push_webhooks,
    "send-mail": delivery.send_mail,
}


def _last_status(conn, name: str) -> str | None:
    """How the latest finished run of the job ended."""
    return db.scalar(
        conn,
        "SELECT status FROM job_runs WHERE job = ? AND status <> 'running'"
        " ORDER BY id DESC LIMIT 1",
        (name,),
    )


def run(name: str, conn, config, day: str | None = None) -> dict:
    """Run one job and return its row from job_runs.

    A failing job does not raise. Admins are told about the first of several failures in a row.
    """
    if name not in JOBS:
        raise NotFound(f"no job {name}")
    run_id = db.insert(conn, "job_runs", {"job": name, "started_at": util.now()})
    conn.commit()
    try:
        with db.transaction(conn):
            note = JOBS[name](conn, config, day or util.today())
        status = "ok"
    except Exception as exc:
        log.exception("job %s failed", name)
        status, note = "failed", str(exc) or type(exc).__name__
    with db.transaction(conn):
        if status == "failed" and _last_status(conn, name) != "failed":
            notify.send(conn, "job_failed", "admin", job=name, error=note)
        db.update(conn, "job_runs", run_id, {
            "status": status, "note": note, "finished_at": util.now(),
        })
    return db.one(conn, "SELECT * FROM job_runs WHERE id = ?", (run_id,))


def parse_schedule(text: str) -> tuple[str, int]:
    """Minutes after midnight UTC for a daily job, minutes between two runs for the others."""
    if match := re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", text):
        return "daily", int(match[1]) * 60 + int(match[2])
    if match := re.fullmatch(r"every ([1-9]\d*)m", text):
        return "every", int(match[1])
    raise ConfigError(f"bad job schedule {text!r}")


def _is_due(kind: str, minutes: int, last: str | None, now: str) -> bool:
    if kind == "daily":
        passed = int(now[11:13]) * 60 + int(now[14:16]) >= minutes
        return passed and (last is None or last[:10] < now[:10])
    # Whole minutes: cron may fire a second earlier than last time.
    return last is None or last[:16] <= util.shift(now, -minutes * 60)[:16]


def due(conn, config, now: str) -> list[str]:
    schedule = config.get("jobs.schedule")
    names = []
    for name in JOBS:
        if name not in schedule:
            continue
        kind, minutes = parse_schedule(schedule[name])
        last = db.scalar(conn, "SELECT MAX(started_at) FROM job_runs WHERE job = ?", (name,))
        if _is_due(kind, minutes, last, now):
            names.append(name)
    return names
