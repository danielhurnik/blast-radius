"""What a path says about a file, before anybody opens the file.

These rules decide what is never read, what is somebody else's code or a program's output, what counts as a test, and
which language a file is shown as. Paths are relative to the repository, with forward slashes.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from fnmatch import fnmatchcase

CODE = frozenset({"python", "javascript", "typescript", "tsx"})
"""Languages with a parser. Any other text file is kept as plain text: a ticket about a setting has to find it too."""

_SUFFIXES = {
    "python": ".py .pyi .pyw",
    "javascript": ".js .jsx .mjs .cjs",
    "typescript": ".ts .mts .cts",
    "tsx": ".tsx",
    "markdown": ".md .mdx .markdown",
    "rst": ".rst",
    "json": ".json .jsonc .json5 .ipynb .webmanifest",
    "yaml": ".yaml .yml",
    "toml": ".toml",
    "ini": ".ini .cfg .conf .properties .editorconfig",
    "xml": ".xml .svg",
    "html": ".html .htm .jinja .jinja2 .j2 .hbs .ejs",
    "css": ".css .scss .sass .less",
    "sql": ".sql",
    "graphql": ".graphql .gql",
    "protobuf": ".proto",
    "shell": ".sh .bash .zsh .fish",
    "powershell": ".ps1 .psm1",
    "batch": ".bat .cmd",
    "terraform": ".tf",
    "vue": ".vue",
    "svelte": ".svelte",
    "go": ".go",
    "java": ".java",
    "kotlin": ".kt .kts",
    "csharp": ".cs",
    "c": ".c .h",
    "cpp": ".cpp .cc .cxx .hpp",
    "rust": ".rs",
    "ruby": ".rb",
    "php": ".php",
    "swift": ".swift",
    "csv": ".csv .tsv",
}
_BY_SUFFIX = {suffix: language for language, suffixes in _SUFFIXES.items() for suffix in suffixes.split()}
_BY_NAME = {"dockerfile": "dockerfile", "containerfile": "dockerfile", "makefile": "makefile"}

_SECRET = (
    ".env* *.pem *.key *.p12 *.pfx id_rsa* id_ed25519* .npmrc .pypirc .netrc *.tfstate *.tfvars *.kdbx secrets.* "
    # The same things under other names.
    "credentials* .git-credentials .htpasswd _netrc id_dsa* id_ecdsa* *.ppk *.jks *.keystore *.tfstate.*"
).split()
_LOCK = "*.lock *.lockb *.lockfile *-lock.json *-lock.yaml *.lock.json npm-shrinkwrap.json go.sum".split()
_MINIFIED = "*.min.js *.min.mjs *.min.css".split()
_VENDORED = frozenset(
    "node_modules bower_components vendor vendored _vendor third_party site-packages venv .venv".split()
)
# Not `build`, `out` or `lib`: only committed files are ever seen here, and committed folders of that name hold source.
_GENERATED = frozenset("dist generated __generated__ __pycache__ __snapshots__ .next".split())
_GENERATED_FILES = "*.map *.snap *.generated.* *_pb2.py *_pb2.pyi *_pb2_grpc.py".split()
_BINARY = frozenset(
    ".png .jpg .jpeg .gif .webp .avif .ico .icns .bmp .tif .tiff .psd .woff .woff2 .ttf .otf .eot .zip .gz .tgz .bz2 "
    ".xz .7z .rar .tar .jar .war .whl .pdf .doc .docx .xls .xlsx .ppt .pptx .odt .ods .mp3 .mp4 .m4a .mov .avi .webm "
    ".wav .ogg .flac .exe .dll .so .dylib .lib .obj .pyc .pyd .class .wasm .db .sqlite .sqlite3 .parquet .npy .npz "
    ".pkl .onnx".split()
)

_TEST_FOLDERS = frozenset("test tests __tests__ __mocks__ e2e cypress".split())
_PYTHON_TEST = re.compile(r"test_.*|.*_test|tests?|conftest")
_SCRIPT_TEST = re.compile(r".*\.(test|spec|e2e|cy)")


def language(path: str) -> str:
    """Name of the file's language, ``text`` when the name says nothing."""
    stem, dot, ending = path.rpartition("/")[2].lower().rpartition(".")
    return _BY_SUFFIX.get(dot + ending) or _BY_NAME.get(stem or ending, "text")


def holds_secrets(path: str) -> bool:
    """True for files that exist to hold secrets. They are never opened, whatever is in them."""
    *folders, name = path.split("/")
    # Case only counts in code: Credentials.json holds secrets, CredentialsForm.tsx is a form.
    name = name if language(path) in CODE else name.lower()
    return _matches(name, _SECRET) or any(folder.lower().startswith(".env") for folder in folders)


def left_out(path: str) -> str | None:
    """Why a file is not indexed, as the word it is counted under. None when its name gives no reason."""
    *folders, name = path.lower().split("/")
    if holds_secrets(path):
        return "secret"
    if not _VENDORED.isdisjoint(folders):
        return "vendored"
    if not _GENERATED.isdisjoint(folders) or _matches(name, _GENERATED_FILES):
        return "generated"
    if _matches(name, _LOCK):
        return "lock_file"
    if _matches(name, _MINIFIED):
        return "minified"
    if "." + name.rpartition(".")[2] in _BINARY:
        return "binary"
    return None


def is_test(path: str) -> bool:
    """By the usual conventions: a test folder, ``test_x.py``, ``x_test.py``, ``x.test.ts``, ``x.spec.tsx``."""
    *folders, name = path.lower().split("/")
    if not _TEST_FOLDERS.isdisjoint(folders):
        return True
    kind = language(path)
    if kind not in CODE:
        return False
    convention = _PYTHON_TEST if kind == "python" else _SCRIPT_TEST
    return convention.fullmatch(name.rpartition(".")[0]) is not None


def _matches(name: str, patterns: Iterable[str]) -> bool:
    return any(fnmatchcase(name, pattern) for pattern in patterns)
