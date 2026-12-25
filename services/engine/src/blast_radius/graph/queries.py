"""Every Cypher statement in the project.

Two rules, both checked by tests: each query that touches a snapshot is limited to it by ``$repo`` (or by ids that
contain it), and the only things ever written into query text are the hop limit and a snapshot's index suffix, through
``_hops`` and ``snapshot_key``.

Direction of the arrows: ``(a)-[:CALLS|REFERENCES|IMPORTS]->(b)`` means *a uses b*. So the dependents of b are found by
walking the arrows backwards, and its dependencies by following them.

Edge weights: ``1 / sqrt(dependents of b * dependencies of a)``, computed at load. Something the whole codebase uses
says little about any one of its users, and the weight makes that cheap to express in a path product.
"""

from __future__ import annotations

import hashlib

from blast_radius.graph.store import Query

MAX_HOPS = 4


def snapshot_key(repo: str) -> str:
    """Suffix for the label and indexes that belong to one snapshot. Only hex digits, so it is safe in query text."""
    return hashlib.sha256(repo.encode("utf-8")).hexdigest()[:12]


def _hops(limit: int) -> int:
    if type(limit) is not int or not 1 <= limit <= MAX_HOPS:
        raise ValueError(f"hops must be an integer from 1 to {MAX_HOPS}, not {limit!r}")
    return limit


# ---------------------------------------------------------------------------------------------------------------------
# Schema
# ---------------------------------------------------------------------------------------------------------------------

BASE_SCHEMA: tuple[Query, ...] = tuple(
    Query(f"schema.{label.lower()}_id", f"One {label} node per id.", cypher)
    for label, cypher in (
        ("Snapshot", "CREATE CONSTRAINT snapshot_id IF NOT EXISTS FOR (n:Snapshot) REQUIRE n.id IS UNIQUE"),
        ("File", "CREATE CONSTRAINT file_id IF NOT EXISTS FOR (n:File) REQUIRE n.id IS UNIQUE"),
        ("Symbol", "CREATE CONSTRAINT symbol_id IF NOT EXISTS FOR (n:Symbol) REQUIRE n.id IS UNIQUE"),
        ("Chunk", "CREATE CONSTRAINT chunk_id IF NOT EXISTS FOR (n:Chunk) REQUIRE n.id IS UNIQUE"),
        ("Package", "CREATE CONSTRAINT package_id IF NOT EXISTS FOR (n:Package) REQUIRE n.id IS UNIQUE"),
    )
) + tuple(
    Query(f"schema.{name}", purpose, cypher)
    for name, purpose, cypher in (
        ("file_repo", "Files of one snapshot.", "CREATE INDEX file_repo IF NOT EXISTS FOR (n:File) ON (n.repo)"),
        (
            "symbol_repo_name",
            "Symbols of one snapshot by name.",
            "CREATE INDEX symbol_repo_name IF NOT EXISTS FOR (n:Symbol) ON (n.repo, n.name)",
        ),
        (
            "symbol_repo",
            "Symbols of one snapshot.",
            "CREATE INDEX symbol_repo IF NOT EXISTS FOR (n:Symbol) ON (n.repo)",
        ),
        ("chunk_repo", "Chunks of one snapshot.", "CREATE INDEX chunk_repo IF NOT EXISTS FOR (n:Chunk) ON (n.repo)"),
        (
            "package_repo",
            "Packages used by one snapshot.",
            "CREATE INDEX package_repo IF NOT EXISTS FOR (n:Package) ON (n.repo)",
        ),
    )
)

AWAIT_INDEXES = Query("schema.await", "Wait until every index is online.", "CALL db.awaitIndexes(120)")

SHOW_INDEXES = Query(
    "schema.indexes",
    "Every index with its state.",
    "SHOW INDEXES YIELD name, type, state, labelsOrTypes, properties"
    " RETURN name, type, state, labelsOrTypes AS labels, properties ORDER BY name",
)


def create_text_index(repo: str) -> Query:
    """BM25 over one snapshot only.

    Lucene's term statistics are per index. With one shared index, the same ticket would rank differently after a
    second repository was loaded, and the published eval numbers would depend on what else was in the database.
    """
    key = snapshot_key(repo)
    return Query(
        "schema.text_index",
        "Full-text index over the chunks of this snapshot.",
        f"CREATE FULLTEXT INDEX chunk_text_{key} IF NOT EXISTS FOR (c:Chunk_{key}) ON EACH [c.search_text]"
        " OPTIONS {indexConfig: {`fulltext.analyzer`: 'english'}}",
    )


def create_vector_index(repo: str, dimensions: int) -> Query:
    key = snapshot_key(repo)
    return Query(
        "schema.vector_index",
        "Vector index over the chunks of this snapshot.",
        f"CREATE VECTOR INDEX chunk_vector_{key} IF NOT EXISTS FOR (c:Chunk_{key}) ON (c.embedding)"
        f" OPTIONS {{indexConfig: {{`vector.dimensions`: {int(dimensions)}, `vector.similarity_function`: 'cosine'}}}}",
    )


def drop_snapshot_indexes(repo: str) -> tuple[Query, ...]:
    key = snapshot_key(repo)
    return (
        Query("schema.drop_text_index", "Remove the snapshot's text index.", f"DROP INDEX chunk_text_{key} IF EXISTS"),
        Query(
            "schema.drop_vector_index",
            "Remove the snapshot's vector index.",
            f"DROP INDEX chunk_vector_{key} IF EXISTS",
        ),
    )


# ---------------------------------------------------------------------------------------------------------------------
# Loading
# ---------------------------------------------------------------------------------------------------------------------

LOAD_SNAPSHOT = Query(
    "load.snapshot",
    "The snapshot itself. `ready` stays false until everything else is in.",
    """
MERGE (s:Snapshot {id: $repo})
SET s.name = $name, s.commit = $commit, s.ref = $ref, s.embedding_model = $embedding_model,
    s.embedding_digest = $embedding_digest, s.ready = false
RETURN count(s) AS n
""",
)

LOAD_FILES = Query(
    "load.files",
    "One node per tracked file that is not skipped.",
    """
UNWIND $rows AS row
MATCH (s:Snapshot {id: $repo})
MERGE (f:File {id: row.id})
SET f.repo = $repo, f.path = row.path, f.language = row.language, f.blob = row.blob, f.loc = row.loc,
    f.is_test = row.is_test, f.has_error = row.has_error
MERGE (s)-[:HAS_FILE]->(f)
RETURN count(f) AS n
""",
)

LOAD_SYMBOLS = Query(
    "load.symbols",
    "Functions, classes, components and so on, attached to the file that defines them.",
    """
UNWIND $rows AS row
MATCH (f:File {id: row.file_id})
MERGE (s:Symbol {id: row.id})
SET s.repo = $repo, s.file = row.file, s.name = row.name, s.qualname = row.qualname, s.kind = row.kind,
    s.start_line = row.start_line, s.end_line = row.end_line, s.signature = row.signature, s.doc = row.doc,
    s.exported = row.exported
MERGE (f)-[:DEFINES]->(s)
RETURN count(s) AS n
""",
)

LOAD_MEMBERS = Query(
    "load.members",
    "Which class or function a symbol is defined in.",
    """
UNWIND $rows AS row
MATCH (parent:Symbol {id: row.parent})
MATCH (child:Symbol {id: row.child})
MERGE (parent)-[:HAS_MEMBER]->(child)
RETURN count(child) AS n
""",
)

LOAD_CALLS = Query(
    "load.calls",
    "Resolved calls between symbols.",
    """
UNWIND $rows AS row
MATCH (a:Symbol {id: row.source})
MATCH (b:Symbol {id: row.target})
MERGE (a)-[r:CALLS]->(b)
SET r.lines = row.lines, r.weight = row.weight
RETURN count(r) AS n
""",
)

LOAD_REFERENCES = Query(
    "load.references",
    "Other uses of a symbol: base classes, types, JSX, decorators, functions passed as values.",
    """
UNWIND $rows AS row
MATCH (a:Symbol {id: row.source})
MATCH (b:Symbol {id: row.target})
MERGE (a)-[r:REFERENCES]->(b)
SET r.lines = row.lines, r.weight = row.weight
RETURN count(r) AS n
""",
)

LOAD_IMPORTS = Query(
    "load.imports",
    "Imports between files, with the imported names.",
    """
UNWIND $rows AS row
MATCH (a:File {id: row.source})
MATCH (b:File {id: row.target})
MERGE (a)-[r:IMPORTS]->(b)
SET r.names = row.names, r.line = row.line, r.weight = row.weight
RETURN count(r) AS n
""",
)

LOAD_PACKAGES = Query(
    "load.packages",
    "Third-party packages a file imports.",
    """
UNWIND $rows AS row
MATCH (f:File {id: row.file_id})
MERGE (p:Package {id: row.id})
SET p.repo = $repo, p.name = row.name
MERGE (f)-[u:USES_PACKAGE]->(p)
RETURN count(u) AS n
""",
)


def load_chunks(repo: str) -> Query:
    """Chunks carry a second label that belongs to their snapshot; its text and vector indexes cover that label."""
    return Query(
        "load.chunks",
        "Pieces of source text with their embedding.",
        f"""
UNWIND $rows AS row
MATCH (f:File {{id: row.file_id}})
MERGE (c:Chunk {{id: row.id}})
SET c:Chunk_{snapshot_key(repo)},
    c.repo = $repo, c.file = row.file, c.start_line = row.start_line, c.end_line = row.end_line, c.text = row.text,
    c.search_text = row.search_text, c.embedding = row.embedding
MERGE (c)-[:OF_FILE]->(f)
WITH c, row
OPTIONAL MATCH (s:Symbol {{id: row.symbol_id}})
FOREACH (_ IN CASE WHEN s IS NULL THEN [] ELSE [1] END | MERGE (c)-[:OF_SYMBOL]->(s))
RETURN count(c) AS n
""",
    )


MARK_READY = Query(
    "load.ready",
    "Make the snapshot visible to readers.",
    "MATCH (s:Snapshot {id: $repo}) SET s.ready = true RETURN count(s) AS n",
)

DELETE_SNAPSHOT = Query(
    "load.delete",
    "Remove one snapshot in small transactions.",
    """
MATCH (n) WHERE (n:File OR n:Symbol OR n:Chunk OR n:Package) AND n.repo = $repo
CALL (n) { DETACH DELETE n } IN TRANSACTIONS OF 1000 ROWS
""",
)

DELETE_SNAPSHOT_NODE = Query(
    "load.delete_snapshot",
    "Remove the snapshot node.",
    "MATCH (s:Snapshot {id: $repo}) DETACH DELETE s RETURN count(s) AS n",
)

COUNTS = Query(
    "load.counts",
    "What is stored for one snapshot, by kind.",
    """
MATCH (n) WHERE (n:File OR n:Symbol OR n:Chunk) AND n.repo = $repo
WITH CASE WHEN n:File THEN 'files' WHEN n:Symbol THEN 'symbols' ELSE 'chunks' END AS kind, count(*) AS n
RETURN kind, n
UNION ALL
MATCH (a:File {repo: $repo})-[r:IMPORTS]->(:File) RETURN type(r) AS kind, count(r) AS n
UNION ALL
MATCH (a:Symbol {repo: $repo})-[r:CALLS|REFERENCES|HAS_MEMBER]->(:Symbol) RETURN type(r) AS kind, count(r) AS n
""",
)

LIST_SNAPSHOTS = Query(
    "snapshots",
    "Snapshots that are completely loaded.",
    "MATCH (s:Snapshot) RETURN s.id AS id, s.ready AS ready ORDER BY id",
)

SNAPSHOT = Query(
    "snapshot",
    "Which commit this snapshot shows, and which model made its vectors.",
    "MATCH (s:Snapshot {id: $repo}) WHERE s.ready"
    " RETURN s.commit AS commit, s.embedding_model AS embedding_model, s.embedding_digest AS embedding_digest",
)

# ---------------------------------------------------------------------------------------------------------------------
# Text and vector search. Both return the best chunks per file, so a long file gets no bonus for having many of them.
# ---------------------------------------------------------------------------------------------------------------------

_BEST_PER_FILE = """
WITH c, score ORDER BY score DESC, c.id
WITH c.file AS file, max(score) AS score, collect(c)[..$per_file] AS best
ORDER BY score DESC, file LIMIT $files
UNWIND range(0, size(best) - 1) AS position
WITH file, score, position, best[position] AS chunk
OPTIONAL MATCH (chunk)-[:OF_SYMBOL]->(s:Symbol)
RETURN file, score, position, chunk.id AS chunk, chunk.start_line AS start_line, chunk.end_line AS end_line,
       s.id AS symbol
ORDER BY score DESC, file, position
"""


def lexical_search(repo: str) -> Query:
    return Query(
        "search.lexical",
        "BM25 over code, symbol names and paths of this snapshot. Best chunks per file.",
        f"""
CALL db.index.fulltext.queryNodes('chunk_text_{snapshot_key(repo)}', $terms) YIELD node AS c, score
WHERE c.repo = $repo
{_BEST_PER_FILE.strip()}
""",
    )


VECTOR_SEARCH_EXACT = Query(
    "search.vector_exact",
    "Cosine similarity between the ticket and every chunk of this snapshot. Best chunks per file.",
    f"""
MATCH (c:Chunk {{repo: $repo}})
WITH c, vector.similarity.cosine(c.embedding, $vector) AS score
{_BEST_PER_FILE.strip()}
""",
)


def vector_search_index(repo: str) -> Query:
    return Query(
        "search.vector_index",
        "Nearest chunks to the ticket from this snapshot's vector index. Best chunks per file.",
        f"""
CALL db.index.vector.queryNodes('chunk_vector_{snapshot_key(repo)}', $nearest, $vector) YIELD node AS c, score
WHERE c.repo = $repo
{_BEST_PER_FILE.strip()}
""",
    )


# ---------------------------------------------------------------------------------------------------------------------
# Graph expansion. Four walks: over symbols or files, towards dependents or dependencies. A path never mixes them.
# ---------------------------------------------------------------------------------------------------------------------

_STEP = """{file: n.file, symbol: n.qualname, kind: n.kind, start_line: n.start_line}"""
_PATH_OF_SYMBOLS = (
    f"[n IN nodes(p) | {_STEP}] AS steps, [r IN relationships(p) | {{via: type(r), lines: r.lines}}] AS links"
)


def expand_symbols(relation: str, hops: int) -> Query:
    """From matched symbols (and the members of a matched class) to the symbols that use them, or that they use.

    For each entry file and each file reached, one path is kept to be shown: fewest hops first, then the largest product
    of ``decay * weight`` along the way, then the smallest ids so that ties never depend on storage order. The weight of
    the file is the largest product of all paths found, which may belong to a longer path to another of its symbols.
    """
    arrow = {"dependent": "<-[:CALLS|REFERENCES]-", "dependency": "-[:CALLS|REFERENCES]->"}[relation]
    purpose = {
        "dependent": "Who uses the matched symbols, directly or through others.",
        "dependency": "What the matched symbols rely on, directly or through others.",
    }[relation]
    return Query(
        f"expand.symbols.{relation}",
        purpose,
        f"""
UNWIND $seeds AS seed
MATCH (root:Symbol {{id: seed.symbol}})-[:HAS_MEMBER]->{{0,1}}(start:Symbol)
WITH DISTINCT seed.file AS entry, start
MATCH p = ALL SHORTEST (start) ((){arrow}()){{1,{_hops(hops)}}} (end:Symbol)
WHERE end.file <> entry
WITH entry, end, p, length(p) AS hops, [n IN nodes(p) | n.id] AS ids,
     reduce(w = 1.0, r IN relationships(p) | w * $decay * r.weight) AS weight
ORDER BY hops, weight DESC, ids
WITH entry, end.file AS file, collect({{p: p, hops: hops, weight: weight}})[0] AS best,
     collect(DISTINCT end.qualname)[..5] AS symbols, max(weight) AS strongest
WITH entry, file, symbols, strongest, best.hops AS hops, best.p AS p
RETURN entry, file, hops, strongest AS weight, symbols, {_PATH_OF_SYMBOLS}
ORDER BY entry, weight DESC, file
""",
    )


def expand_files(relation: str, hops: int) -> Query:
    """From entry files along imports.

    Towards dependents, the first step only follows imports that bring in one of the matched names; an import of the
    whole module always counts. That keeps a match in one corner of a shared file from pulling in all its importers.
    """
    arrow = {"dependent": "<-[{}:IMPORTS]-", "dependency": "-[{}:IMPORTS]->"}[relation]
    # Cypher does not accept a repetition of {0,0}, so a single hop has to be written without one.
    further = f"(:File) ((){arrow.format('')}()){{0,{hops - 1}}} " if _hops(hops) > 1 else ""
    names = (
        "(size(seed.names) = 0 OR size(first.names) = 0 OR any(name IN first.names WHERE name IN seed.names)) AND "
        if relation == "dependent"
        else ""
    )
    purpose = {
        "dependent": "Files that import the matched names, directly or through others.",
        "dependency": "Files that the entry files import, directly or through others.",
    }[relation]
    return Query(
        f"expand.files.{relation}",
        purpose,
        f"""
UNWIND $seeds AS seed
MATCH (start:File {{id: seed.file_id}})
MATCH p = (start){arrow.format("first")}{further}(end:File)
WHERE {names}end <> start
WITH seed.file AS entry, end, p, length(p) AS hops, [n IN nodes(p) | n.id] AS ids,
     reduce(w = 1.0, r IN relationships(p) | w * $decay * r.weight) AS weight
ORDER BY hops, weight DESC, ids
WITH entry, end.path AS file, collect({{p: p, hops: hops, weight: weight}})[0] AS best
WITH entry, file, best.hops AS hops, best.weight AS weight, best.p AS p
RETURN entry, file, hops, weight, [] AS symbols,
       [n IN nodes(p) | {{file: n.path, symbol: null, kind: 'file', start_line: 1}}] AS steps,
       [r IN relationships(p) | {{via: type(r), lines: [r.line]}}] AS links
ORDER BY entry, weight DESC, file
""",
    )


# ---------------------------------------------------------------------------------------------------------------------
# Lookups
# ---------------------------------------------------------------------------------------------------------------------

FILES = Query(
    "files",
    "Every file of the snapshot.",
    "MATCH (f:File {repo: $repo})"
    " RETURN f.path AS path, f.language AS language, f.is_test AS is_test, f.loc AS loc ORDER BY path",
)

CHUNK_COUNT = Query(
    "chunks.count",
    "How many chunks the snapshot has.",
    "MATCH (c:Chunk {repo: $repo}) RETURN count(c) AS n",
)

SYMBOLS_BY_ID = Query(
    "symbols.by_id",
    "Details of the symbols that will be shown as evidence.",
    """
UNWIND $ids AS id
MATCH (s:Symbol {id: id})
RETURN s.id AS id, s.file AS file, s.name AS name, s.qualname AS qualname, s.kind AS kind,
       s.start_line AS start_line, s.end_line AS end_line, s.signature AS signature
""",
)

SYMBOLS_OF_FILES = Query(
    "symbols.of_files",
    "Symbols defined in the given files.",
    """
MATCH (s:Symbol {repo: $repo}) WHERE s.file IN $files AND s.kind <> 'module'
RETURN s.id AS id, s.file AS file, s.name AS name, s.qualname AS qualname, s.kind AS kind,
       s.start_line AS start_line, s.end_line AS end_line, s.signature AS signature
ORDER BY file, start_line, id
""",
)

CHUNKS_OF_FILES = Query(
    "chunks.of_files",
    "Stored source text of the given files.",
    """
MATCH (c:Chunk {repo: $repo}) WHERE c.file IN $files
OPTIONAL MATCH (c)-[:OF_SYMBOL]->(s:Symbol)
RETURN c.file AS file, c.start_line AS start_line, c.end_line AS end_line, c.text AS text, s.id AS symbol
ORDER BY file, start_line, c.id
""",
)

SIMILAR_FILES = Query(
    "evals.similar_files",
    "Files whose code is closest to that of one file, by their best pair of chunks.",
    """
MATCH (a:Chunk {repo: $repo, file: $file})
MATCH (b:Chunk {repo: $repo}) WHERE b.file <> $file
RETURN b.file AS file, max(vector.similarity.cosine(a.embedding, b.embedding)) AS score
ORDER BY score DESC, file LIMIT $limit
""",
)

KNOWN_NAMES = Query(
    "critic.known_names",
    "Which of the names written in the plan exist in this snapshot.",
    """
UNWIND $names AS name
CALL (name) {
  MATCH (s:Symbol {repo: $repo, name: name}) RETURN 'symbol' AS found, s.file AS file ORDER BY file LIMIT 1
  UNION
  MATCH (f:File {repo: $repo}) WHERE f.path = name OR f.path ENDS WITH '/' + name
  RETURN 'file' AS found, f.path AS file ORDER BY file LIMIT 1
  UNION
  MATCH (p:Package {repo: $repo, name: name}) RETURN 'package' AS found, null AS file LIMIT 1
}
RETURN name, found, file
""",
)

WRITTEN_NAMES = Query(
    "critic.written_names",
    "Which of the other names occur anywhere in the text of this snapshot, for example as a column or a setting.",
    """
UNWIND $names AS name
CALL (name) {
  MATCH (c:Chunk {repo: $repo}) WHERE ' ' + c.search_text + ' ' CONTAINS ' ' + name + ' '
  RETURN c.file AS file LIMIT 1
}
RETURN name, file
""",
)

DIRECT_USES = Query(
    "critic.direct_uses",
    "Where other files use what the plan edits. Tests are listed on their own.",
    """
UNWIND $seeds AS seed
CALL (seed) {
  MATCH (:Symbol {id: seed.symbol})-[:HAS_MEMBER]->{0,1}(:Symbol)<-[r:CALLS|REFERENCES]-(user:Symbol)
  RETURN user.file AS file, user.qualname AS symbol, type(r) AS via, r.lines AS lines
  UNION
  MATCH (:File {id: seed.file_id})<-[r:IMPORTS]-(user:File)
  WHERE seed.symbol IS NULL OR any(name IN r.names WHERE name IN seed.names)
  RETURN user.path AS file, null AS symbol, type(r) AS via, [r.line] AS lines
}
MATCH (f:File {id: $repo + '::' + file}) WHERE file <> seed.file AND NOT f.is_test
RETURN DISTINCT seed.uses AS uses, file, symbol, via, lines
ORDER BY file, via = 'IMPORTS', lines[0], symbol, uses
""",
)

NEIGHBOURS = Query(
    "neighbours",
    "What is one step away from a symbol or a file.",
    """
MATCH (n) WHERE (n:Symbol OR n:File) AND n.repo = $repo AND n.id = $id
MATCH (n)-[r:CALLS|REFERENCES|IMPORTS]-(m)
WITH m, r, CASE WHEN startNode(r) = n THEN 'dependency' ELSE 'dependent' END AS direction
RETURN coalesce(m.file, m.path) AS file, m.qualname AS symbol, coalesce(m.kind, 'file') AS kind,
       coalesce(r.lines[0], r.line, m.start_line, 1) AS line, type(r) AS via, direction
ORDER BY direction DESC, r.weight DESC, file, symbol LIMIT 60
""",
)
