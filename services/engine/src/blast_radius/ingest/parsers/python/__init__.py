"""Python source to a ``ParsedFile``.

What becomes a symbol: functions and classes at the top level and in classes, and the variables and type aliases of
the module. What a function defines inside of itself belongs to the function.
"""

from __future__ import annotations

import builtins

from tree_sitter import Node

from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.nodes import parts, read
from blast_radius.ingest.parsers.python import bindings, definitions, uses
from blast_radius.ingest.parsers.python.names import LANGUAGE, is_private
from blast_radius.ingest.parsers.records import ParsedFile
from blast_radius.ingest.parsers.scopes import Expression
from blast_radius.ingest.parsers.walk import Next, Place, Visit, broken, nothing, walk

_KNOWN = frozenset(dir(builtins)) | {"__file__", "__path__", "__class__"}


def parse_python(file: ParsedFile, source: bytes) -> ParsedFile:
    draft, root = Draft(file, source, _KNOWN), read(LANGUAGE, source)
    file.has_error = root is None or root.has_error
    if root is not None:
        draft.document(draft.module, definitions.documentation(root))
        walk(draft, root, _VISITS)
    for name in draft.top.names:
        draft.export(name, Expression(name))
    if not draft.public:  # there is no __all__
        draft.public = {name for name in draft.top.names if not is_private(name)}
    return draft.finish()


def _pattern(draft: Draft, node: Node, place: Place) -> Next:
    """One name in a ``case`` catches the value. A name with members is compared with it."""
    visit = bindings.caught if len(parts(node)) == 1 else uses.pattern_use
    return visit(draft, node, place)


_VISITS: dict[str, Visit] = {
    "comment": nothing,
    "future_import_statement": nothing,
    "decorated_definition": definitions.decorated,
    "function_definition": definitions.function,
    "class_definition": definitions.class_,
    "lambda": definitions.lambda_,
    "type_alias_statement": definitions.type_alias,
    "import_statement": bindings.import_,
    "import_from_statement": bindings.import_from,
    "global_statement": bindings.global_,
    "nonlocal_statement": bindings.global_,
    "assignment": bindings.assignment,
    "augmented_assignment": bindings.augmented,
    "named_expression": bindings.walrus,
    "with_statement": bindings.with_,
    "except_clause": bindings.except_,
    "for_statement": bindings.for_,
    "list_comprehension": bindings.comprehension,
    "set_comprehension": bindings.comprehension,
    "dictionary_comprehension": bindings.comprehension,
    "generator_expression": bindings.comprehension,
    "return_statement": bindings.return_,
    "yield": bindings.yield_,
    "as_pattern": bindings.named,
    "splat_pattern": bindings.caught,
    "dotted_name": _pattern,
    "class_pattern": uses.class_pattern,
    "keyword_pattern": uses.keyword_pattern,
    "type": uses.annotation,
    "generic_type": uses.arguments_of_type,
    "subscript": uses.arguments_of_type,
    "string": uses.string,
    "identifier": uses.use,
    "attribute": uses.use,
    "call": uses.call,
    "decorator": uses.decorator,
    "keyword_argument": uses.keyword_argument,
    "ERROR": broken,
}
