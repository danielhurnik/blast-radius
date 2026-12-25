"""JavaScript, TypeScript and JSX source to a ``ParsedFile``.

What becomes a symbol: everything declared at the top level or in a namespace, and the functions among the members of
classes and objects. What a function declares inside of itself belongs to the function.
"""

from __future__ import annotations

import re

import tree_sitter_javascript
import tree_sitter_typescript
from tree_sitter import Language, Node

from blast_radius.ingest.parsers.draft import Draft
from blast_radius.ingest.parsers.javascript import functions, members, modules, targets, uses, variables
from blast_radius.ingest.parsers.nodes import read
from blast_radius.ingest.parsers.records import ParsedFile
from blast_radius.ingest.parsers.walk import Next, Place, Visit, broken, nothing, walk

_LANGUAGES = {
    "javascript": Language(tree_sitter_javascript.language()),
    "typescript": Language(tree_sitter_typescript.language_typescript()),
    "tsx": Language(tree_sitter_typescript.language_tsx()),
}

_ENDS_A_TYPE = re.compile(rb"([\w$)\]}'\"]|(?<!=)>)$")


def parse_javascript(file: ParsedFile, source: bytes) -> ParsedFile:
    language = _LANGUAGES[file.language]
    draft, root = Draft(file, source, None), read(language, source)
    if root is not None and root.has_error:
        root = read(language, _mended(source))
    file.has_error = root is None or root.has_error
    if root is not None:
        walk(draft, root, _VISITS)
    return draft.finish()


def _mended(source: bytes) -> bytes:
    """The source without two things that the grammar does not know, and with everything else still in its place.

    One is ``export type * from "./shop"``. The other is an interface without semicolons, where a line that begins
    with ``<T>(`` is a new member and not the rest of the line before.
    """
    lines, before = [], b""
    for line in source.split(b"\n"):
        code = line.strip()
        if code.startswith(b"export type *"):
            line = line.replace(b"type", b"    ", 1)
        elif code.startswith(b"<") and line[0] != code[0] and _ENDS_A_TYPE.search(before):
            start = line.index(b"<")
            line = line[: start - 1] + b";" + line[start:]
        if code and not code.startswith((b"//", b"/*", b"*")):
            before = code
        lines.append(line)
    return b"\n".join(lines)


def _comment(draft: Draft, node: Node, _place: Place) -> Next:
    draft.comment = node
    return []


_VISITS: dict[str, Visit] = {
    "comment": _comment,
    "import_statement": modules.import_,
    "export_statement": modules.export,
    "assignment_expression": modules.assignment,
    "augmented_assignment_expression": variables.augmented,
    "lexical_declaration": variables.declaration,
    "variable_declaration": variables.declaration,
    "function_declaration": functions.declaration,
    "generator_function_declaration": functions.declaration,
    "function_signature": functions.declaration,
    "arrow_function": functions.value,
    "function_expression": functions.value,
    "generator_function": functions.value,
    "method_definition": functions.value,
    "function_type": functions.type_,
    "constructor_type": functions.type_,
    "call_signature": functions.type_,
    "construct_signature": functions.type_,
    "return_statement": functions.return_,
    "yield_expression": functions.yield_,
    "class_declaration": members.class_declaration,
    "abstract_class_declaration": members.class_declaration,
    "class": members.class_value,
    "interface_declaration": members.interface,
    "property_signature": members.signature,
    "method_signature": members.signature,
    "type_alias_declaration": members.type_alias,
    "enum_declaration": members.enum,
    "internal_module": members.namespace,
    "module": members.namespace,
    "statement_block": targets.in_block,
    "switch_body": targets.in_block,
    "for_statement": targets.in_block,
    "conditional_type": uses.condition,
    "for_in_statement": targets.for_in,
    "catch_clause": targets.catch_clause,
    "identifier": uses.use,
    "shorthand_property_identifier": uses.use,
    "member_expression": uses.use,
    "call_expression": uses.call,
    "new_expression": uses.call,
    "decorator": uses.decorator,
    "jsx_opening_element": uses.element,
    "jsx_self_closing_element": uses.element,
    "jsx_closing_element": nothing,
    "jsx_namespace_name": nothing,
    "type_identifier": uses.type_use,
    "nested_type_identifier": uses.type_use,
    "type_parameter": uses.type_variable,
    "infer_type": uses.inferred,
    "mapped_type_clause": uses.type_variable,
    "type_predicate": uses.type_predicate,
    "index_signature": uses.index_signature,
    "ERROR": broken,
}
