import argparse
import sys
from contextlib import closing

from larkspur import db
from larkspur.config import load_config
from larkspur.errors import ConfigError


def cmd_migrate(args, config) -> int:
    with closing(db.connect(config.get("database.path"))) as conn:
        print("\n".join(db.migrate(conn)) or "up to date")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="larkspur")
    parser.add_argument("--env", help="config to lay over base.yaml, LARKSPUR_ENV by default")
    commands = parser.add_subparsers(dest="command", required=True)
    sub = commands.add_parser("migrate", help="apply new migrations")
    sub.set_defaults(func=cmd_migrate)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args, load_config(args.env))
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
