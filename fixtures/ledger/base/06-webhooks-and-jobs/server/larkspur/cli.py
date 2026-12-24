import argparse
import getpass
import logging
import sys
from contextlib import closing
from pathlib import Path

from larkspur import db, util, validate
from larkspur.app import create_app, serve
from larkspur.config import Config, load_config
from larkspur.errors import ConfigError, Conflict, Invalid, LedgerError
from larkspur.jobs import registry
from larkspur.services import batches, fx
from larkspur.store import users as user_store
from larkspur.web import auth


def _open(config: Config):
    conn = db.connect(config.get("database.path"))
    db.migrate(conn)
    return closing(conn)


def cmd_migrate(args, config) -> int:
    with closing(db.connect(config.get("database.path"))) as conn:
        print("\n".join(db.migrate(conn)) or "up to date")
    return 0


def cmd_serve(args, config) -> int:
    serve(create_app(config))
    return 0


def cmd_create_user(args, config) -> int:
    email = validate.email({"email": args.email})
    if args.password_stdin:
        password = sys.stdin.readline().rstrip("\r\n")
    else:
        password = getpass.getpass(f"Password for {email}: ")
    if len(password) < auth.MIN_PASSWORD:
        raise Invalid(f"password needs at least {auth.MIN_PASSWORD} characters")
    with _open(config) as conn, db.transaction(conn):
        if user_store.by_email(conn, email):
            raise Conflict(f"{email} already has an account")
        user_store.add(conn, {
            "id": util.new_id("usr"),
            "email": email,
            "name": args.name,
            "role": args.role,
            "locale": args.locale,
            "password_hash": auth.hash_password(password),
            "created_at": util.now(),
        })
    print(f"created {email} as {args.role}")
    return 0


def cmd_import_rates(args, config) -> int:
    text = Path(args.file).read_text(encoding="utf-8")
    with _open(config) as conn, db.transaction(conn):
        print(f"{fx.import_csv(conn, text, 'cli')} rates imported")
    return 0


def cmd_export_batch(args, config) -> int:
    with _open(config) as conn:
        text = batches.export_csv(conn, args.batch_id)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8", newline="\n")
    else:
        sys.stdout.write(text)
    return 0


def _run(conn, config, name: str, day: str | None = None) -> int:
    row = registry.run(name, conn, config, day)
    print(f"{name}: {row['status']}, {row['note']}")
    return 1 if row["status"] == "failed" else 0


def cmd_run_job(args, config) -> int:
    day = validate.day({"day": args.day}, "day")
    with _open(config) as conn:
        return _run(conn, config, args.name, day)


def cmd_run_due(args, config) -> int:
    with _open(config) as conn:
        names = registry.due(conn, config, util.now())
        return max([_run(conn, config, name) for name in names], default=0)


def cmd_jobs(args, config) -> int:
    schedule = config.get("jobs.schedule")
    for name in registry.JOBS:
        print(f"{name:<22}{schedule.get(name, 'not scheduled')}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="larkspur")
    parser.add_argument("--env", help="config to lay over base.yaml, LARKSPUR_ENV by default")
    commands = parser.add_subparsers(dest="command", required=True)

    def command(name: str, func, help: str) -> argparse.ArgumentParser:
        sub = commands.add_parser(name, help=help)
        sub.set_defaults(func=func)
        return sub

    command("migrate", cmd_migrate, "apply new migrations")
    command("serve", cmd_serve, "run the HTTP server")
    sub = command("create-user", cmd_create_user, "add a console user")
    sub.add_argument("email")
    sub.add_argument("name")
    sub.add_argument("role", choices=user_store.ROLES)
    sub.add_argument("--locale", choices=("en", "cs"), default="en")
    sub.add_argument("--password-stdin", action="store_true", help="read one line from stdin")
    sub = command("import-rates", cmd_import_rates, "load a day;currency;rate file")
    sub.add_argument("file")
    sub = command("export-batch", cmd_export_batch, "write the bank file of a payout batch")
    sub.add_argument("batch_id")
    sub.add_argument("--out", help="file to write instead of stdout")
    sub = command("run-job", cmd_run_job, "run one job now")
    sub.add_argument("name")
    sub.add_argument("--day", help="YYYY-MM-DD, today by default")
    command("run-due", cmd_run_due, "run every job that is due")
    command("jobs", cmd_jobs, "list jobs and schedules")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.env)
        logging.basicConfig(level=config.get("logging.level").upper())
        return args.func(args, config)
    except (LedgerError, ConfigError) as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
