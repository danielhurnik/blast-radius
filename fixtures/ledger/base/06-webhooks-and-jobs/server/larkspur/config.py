"""Settings from the YAML files in config/, with a few overrides from the environment.

base.yaml has every key; the file of the current environment is laid over it. Only the part of
YAML the files need is understood: nested maps, lists of scalars, comments, strings, integers,
true, false and null.
"""

import os
import re
from pathlib import Path

from larkspur.errors import ConfigError

DEFAULT_DIR = Path(__file__).resolve().parents[2] / "config"

ENV_OVERRIDES = {
    "LARKSPUR_DB": "database.path",
    "LARKSPUR_PORT": "server.port",
    "LARKSPUR_LOG_LEVEL": "logging.level",
    "LARKSPUR_SMTP_PASSWORD": "notifications.smtp_password",
}

_ENTRY = re.compile(r"([A-Za-z0-9_-]+):(?:\s+(.*))?")
_CONSTANTS = {"true": True, "false": False, "null": None}


class Config:
    def __init__(self, values: dict, env: str = "development"):
        self.env = env
        self._values = values

    def get(self, key: str, default=...):
        """Look up a dotted key; a section comes back as a dict."""
        node = self._values
        for part in key.split("."):
            if not isinstance(node, dict) or part not in node:
                if default is ...:
                    raise ConfigError(f"missing setting {key}")
                return default
            node = node[part]
        return node

    def set(self, key: str, value) -> None:
        *sections, name = key.split(".")
        node = self._values
        for part in sections:
            node = node.setdefault(part, {})
        node[name] = value


def parse_yaml(text: str) -> dict:
    rows = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = _strip_comment(raw).rstrip()
        if not line:
            continue
        content = line.lstrip()
        indent = len(line) - len(content)
        if indent % 2 or "\t" in line[:indent]:
            raise ConfigError(f"line {number}: indent by two spaces")
        rows.append((number, indent, content))
    values, _ = _read_map(rows, 0, 0)
    return values


def _strip_comment(line: str) -> str:
    quoted = False
    for i, char in enumerate(line):
        if char == '"':
            quoted = not quoted
        elif char == "#" and not quoted and (i == 0 or line[i - 1] == " "):
            return line[:i]
    return line


def _read_map(rows: list, pos: int, indent: int) -> tuple[dict, int]:
    result = {}
    while pos < len(rows) and rows[pos][1] >= indent:
        number, depth, content = rows[pos]
        entry = _ENTRY.fullmatch(content)
        if depth > indent or entry is None:
            raise ConfigError(f"line {number}: expected 'key: value'")
        key, raw = entry.groups()
        if key in result:
            raise ConfigError(f"line {number}: {key} appears twice")
        pos += 1
        if raw:
            result[key] = _scalar(raw, number)
        elif pos < len(rows) and rows[pos][1] > indent:
            read = _read_list if rows[pos][2].startswith("- ") else _read_map
            result[key], pos = read(rows, pos, indent + 2)
        else:
            result[key] = None
    return result, pos


def _read_list(rows: list, pos: int, indent: int) -> tuple[list, int]:
    items = []
    while pos < len(rows) and rows[pos][1] >= indent:
        number, depth, content = rows[pos]
        if depth > indent or not content.startswith("- "):
            raise ConfigError(f"line {number}: expected '- value'")
        items.append(_scalar(content[2:].strip(), number))
        pos += 1
    return items, pos


def _scalar(raw: str, number: int):
    if raw.startswith('"'):
        if len(raw) < 2 or raw.find('"', 1) != len(raw) - 1:
            raise ConfigError(f"line {number}: badly quoted value")
        return raw[1:-1]
    if raw[0] in "[{&*|>'":
        raise ConfigError(f"line {number}: {raw[0]} is not supported here")
    if raw in _CONSTANTS:
        return _CONSTANTS[raw]
    return int(raw) if re.fullmatch(r"-?[0-9]+", raw) else raw


def _merge(base: dict, over: dict) -> dict:
    merged = dict(base)
    for key, value in over.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            value = _merge(merged[key], value)
        merged[key] = value
    return merged


def _read_file(path: Path) -> dict:
    try:
        return parse_yaml(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"no config file {path}") from None
    except ConfigError as exc:
        raise ConfigError(f"{path.name}, {exc}") from None


def _convert(name: str, raw: str, current):
    if isinstance(current, bool):
        return raw.strip().lower() in ("1", "true", "yes")
    if isinstance(current, int):
        try:
            return int(raw)
        except ValueError:
            raise ConfigError(f"{name} must be a whole number") from None
    return raw


def load_config(env: str | None = None, directory: str | None = None, environ=None) -> Config:
    """Read base.yaml and <env>.yaml and apply the overrides from the environment."""
    environ = os.environ if environ is None else environ
    env = env or environ.get("LARKSPUR_ENV") or "development"
    folder = Path(directory or environ.get("LARKSPUR_CONFIG_DIR") or DEFAULT_DIR)
    values = _merge(_read_file(folder / "base.yaml"), _read_file(folder / f"{env}.yaml"))
    config = Config(values, env)
    for name, key in ENV_OVERRIDES.items():
        raw = environ.get(name)
        if raw:
            config.set(key, _convert(name, raw, config.get(key, None)))
    return config
