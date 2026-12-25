"""Which file an import means.

The answer is a path of the snapshot, a folder of Python modules (its path ends with a slash), a ``Package`` when the
import leaves the repository, or None when it should be here and is not, such as generated code that is not committed.
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import accumulate
from posixpath import basename, dirname, join, normpath
from typing import Any

from blast_radius.ingest.filenames import is_test
from blast_radius.ingest.parsers.records import BUILTINS


@dataclass(frozen=True, slots=True)
class Package:
    name: str
    """Empty for what the language or its platform brings along."""


STANDARD = Package("")

_PACKAGE = re.compile(r"(?:@[\w.-]+/)?\w[\w.-]*")
_SOURCE_ROOTS = frozenset("lib python src".split())
"""Folders whose content is importable from everywhere, even a single module that lies there."""

_ENDINGS = (
    ".ts .tsx .d.ts .js .jsx .mts .cts .mjs .cjs .json "
    "/index.ts /index.tsx /index.d.ts /index.js /index.jsx /index.mts /index.mjs /index.cjs"
).split()
_COMPILED = {".js": (".ts", ".tsx", ".d.ts"), ".jsx": (".tsx",), ".mjs": (".mts",), ".cjs": (".cts",)}
"""TypeScript imports a file by the name that it will have once it is compiled."""
_NODE = frozenset(
    "assert async_hooks buffer child_process cluster console constants crypto dgram diagnostics_channel dns domain "
    "events fs http http2 https inspector module net os path perf_hooks process punycode querystring readline repl "
    "stream string_decoder timers tls trace_events tty url util v8 vm wasi worker_threads zlib".split()
)
_JSON_NOISE = re.compile(r'("(?:\\.|[^"\\\n])*")|//[^\n]*|/\*.*?\*/|,(?=\s*[}\]])', re.DOTALL)
"""Comments, and commas at the end of a list. The first group is a string, where the same characters mean nothing."""
_BUILT = re.compile(r"^(?:\./)?(?:build|dist|lib|out)/(?:(?:cjs|esm|types)/)?")
_LONGEST_CHAIN = 10


class Modules:
    def __init__(self, texts: Mapping[str, str]) -> None:
        """``texts`` are all files of the snapshot by path. Only the settings of TypeScript are read."""
        self._texts = texts
        self._folders = {f"{parent}/" for path in texts for parent in accumulate(path.split("/")[:-1], join)}
        self._python = _python_modules(texts)
        self._configurations: dict[str, list[str]] = defaultdict(list)
        for path in sorted(texts, key=lambda path: (len(path), path)):  # tsconfig.json before tsconfig.app.json
            if path.endswith(".json") and basename(path).startswith(("tsconfig", "jsconfig")):
                self._configurations[dirname(path)].append(path)
        self._workspaces = _workspaces(texts)
        self._settings: dict[str, tuple[str, dict[str, Any]] | None] = {}

    def find(self, importer: str, module: str) -> str | Package | None:
        if module == BUILTINS:
            return STANDARD
        if importer.endswith((".py", ".pyi", ".pyw")):
            return self._relative(importer, module) if module.startswith(".") else self._absolute(importer, module)
        return self._script(importer, module.partition("?")[0])  # Vite: ./logo.svg?url

    def below(self, path: str, name: str) -> str | None:
        """The module ``name`` of a Python package, given as its ``__init__.py`` or as its folder."""
        folder = path if path.endswith("/") else f"{dirname(path)}/".lstrip("/")
        if not path.endswith(("/", "/__init__.py", "/__init__.pyi")) or not name.isidentifier():
            return None
        return self._python_file(folder + name)

    # -- Python -------------------------------------------------------------------------------------------------------

    def _python_file(self, target: str) -> str | None:
        for ending in (".py", "/__init__.py", ".pyi", "/__init__.pyi"):
            if target + ending in self._texts:
                return target + ending
        return f"{target}/" if f"{target}/" in self._folders else None

    def _relative(self, importer: str, module: str) -> str | None:
        name = module.lstrip(".")
        folders = importer.split("/")[:-1]
        up = len(module) - len(name) - 1
        if up > len(folders):
            return None
        return self._python_file("/".join([*folders[: len(folders) - up], *(name.split(".") if name else [])]))

    def _absolute(self, importer: str, module: str) -> str | Package | None:
        top = module.partition(".")[0]
        if top in sys.stdlib_module_names:
            return STANDARD
        roots = self._python.get(top, [])
        public = [root for root in roots if self._is_public(root, top)]
        if is_test(importer):  # test runners put the folder of the tests on the path, even when it is a package
            roots = [*roots, f"{dirname(importer)}/".lstrip("/")]
        near = sorted((root for root in roots if importer.startswith(root)), key=len, reverse=True)
        for root in (*near, *public):
            found = self._python_file(root + module.replace(".", "/"))
            # Any folder with a script in it could be a package without an ``__init__.py``. Most of them are none.
            if found and (root in public or not found.endswith("/")):
                return found
        return None if public else Package(top)

    def _is_public(self, root: str, top: str) -> bool:
        """Whether code anywhere can import ``top`` from this folder. A script next to other scripts cannot be."""
        folder = root.rstrip("/").rpartition("/")[2]
        return not root or f"{root}{top}/__init__.py" in self._texts or folder in _SOURCE_ROOTS

    # -- JavaScript and TypeScript ------------------------------------------------------------------------------------

    def _script(self, importer: str, module: str) -> str | Package | None:
        if module.startswith("."):
            return self._script_file(join(dirname(importer), module))
        settings = self._settings_for(dirname(importer))
        if settings is not None:
            for target in _mapped(module, *settings):
                if found := self._script_file(target):
                    return found
        if ":" in module or module.partition("/")[0] in _NODE:  # node:fs, bun:test
            return STANDARD
        package = _PACKAGE.match(module)
        if package is None or module[package.end() :][:1] not in ("", "/"):
            return None
        if package[0] not in self._workspaces:
            return Package(package[0])
        folder, manifest = self._workspaces[package[0]]
        inside = module[package.end() + 1 :]
        candidates = [*_published(manifest, inside), join("src", inside or "index"), inside or "index"]
        return next(filter(None, (self._script_file(join(folder, target)) for target in candidates)), None)

    def _script_file(self, target: str) -> str | None:
        target = normpath(target)
        if target in self._texts:
            return target
        stem, dot, ending = target.rpartition(".")
        candidates = [stem + other for other in _COMPILED.get(dot + ending, ())]
        candidates += [ending.lstrip("/") if target == "." else target + ending for ending in _ENDINGS]
        return next((path for path in candidates if path in self._texts), None)

    def _settings_for(self, folder: str) -> tuple[str, dict[str, Any]] | None:
        """``baseUrl`` and ``paths`` of the nearest configuration that has them, and the folder they start from."""
        while True:
            if folder not in self._settings:
                every = map(self._read_settings, self._configurations.get(folder, ()))
                self._settings[folder] = next(filter(None, every), None)
            if self._settings[folder] or not folder:
                return self._settings[folder]
            folder = dirname(folder)

    def _read_settings(self, path: str) -> tuple[str, dict[str, Any]] | None:
        """The file itself, or the first one it ``extends`` that says something about imports."""
        for _ in range(_LONGEST_CHAIN):
            content = _json(self._texts.get(path, ""))
            options = content.get("compilerOptions")
            if isinstance(options, dict) and ("paths" in options or "baseUrl" in options):
                return dirname(path), options
            base = content.get("extends")
            if not isinstance(base, str) or not base.startswith("."):
                return None
            path = normpath(join(dirname(path), base))
            path = path if path.endswith(".json") else f"{path}.json"
        return None


def _json(text: str) -> dict[str, Any]:
    """A configuration as people write it. Empty when it is broken, or no object."""
    try:
        content = json.loads(_JSON_NOISE.sub(lambda match: match[1] or "", text))
    except (ValueError, RecursionError):
        return {}
    return content if isinstance(content, dict) else {}


def _workspaces(texts: Mapping[str, str]) -> dict[str, tuple[str, dict[str, Any]]]:
    """The packages that this repository makes itself, by name, with their folder and their ``package.json``."""
    found: dict[str, tuple[str, dict[str, Any]]] = {}
    for path in sorted(texts, key=lambda path: (path.count("/"), path)):
        if basename(path) == "package.json":
            manifest = _json(texts[path])
            if isinstance(name := manifest.get("name"), str):
                found.setdefault(name, (dirname(path), manifest))
    return found


def _published(manifest: dict[str, Any], inside: str) -> list[str]:
    """Files that a package says it has under a name. It names compiled files, and their source has the same names."""
    exports = manifest.get("exports")
    key = f"./{inside}" if inside else "."
    entry = exports.get(key) if isinstance(exports, dict) and key in exports else exports if key == "." else None
    entries: list[Any] = (
        [entry] if entry or inside else [manifest.get(name) for name in ("source", "module", "main", "types")]
    )
    targets: list[str] = []
    while entries and len(targets) < _LONGEST_CHAIN:
        entry = entries.pop(0)
        if isinstance(entry, dict):
            entries += entry.values()  # by condition: import, require, types
        elif isinstance(entry, str):
            targets.append(entry)
    return [form for target in targets for form in (_BUILT.sub("src/", target), target)]


def _python_modules(texts: Mapping[str, str]) -> dict[str, list[str]]:
    """Top-level names to the folders they can be imported from, which are those that are not packages themselves."""
    roots: dict[str, set[str]] = {}
    for path in texts:
        if not path.endswith((".py", ".pyi")):
            continue
        *folders, name = path.split("/")
        for depth in range(len(folders) + 1):
            root = "".join(f"{folder}/" for folder in folders[:depth])
            if depth == 0 or f"{root}__init__.py" not in texts:
                top = folders[depth] if depth < len(folders) else name.partition(".")[0]
                roots.setdefault(top, set()).add(root)
    return {top: sorted(found) for top, found in roots.items()}


def _mapped(module: str, folder: str, options: dict[str, Any]) -> list[str]:
    """Where ``paths`` and ``baseUrl`` say that a module is. The entry with the longest beginning counts."""
    base = options.get("baseUrl")
    root = join(folder, base) if isinstance(base, str) else folder
    entries = options.get("paths")
    best: tuple[int, list[str]] = (-1, [])
    for pattern, targets in entries.items() if isinstance(entries, dict) else ():
        start, star, end = pattern.partition("*")
        fits = module.startswith(start) and module[len(start) :].endswith(end) if star else module == pattern
        if fits and len(start) > best[0] and isinstance(targets, list):
            middle = module[len(start) : len(module) - len(end)]
            best = (
                len(start),
                [join(root, target.replace("*", middle)) for target in targets if isinstance(target, str)],
            )
    return [*best[1], *([join(root, module)] if isinstance(base, str) else [])]
