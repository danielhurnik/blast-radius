from __future__ import annotations

from itertools import pairwise

from blast_radius.ingest.chunker import chunk
from blast_radius.ingest.discover import SourceFile
from blast_radius.ingest.filenames import CODE, language
from blast_radius.ingest.gitsource import split_lines
from blast_radius.ingest.ir import ChunkIR
from blast_radius.ingest.parsers import parse
from blast_radius.retrieval.text import index_terms


def cut(path: str, text: str) -> list[ChunkIR]:
    kind = language(path)
    file = SourceFile(path, "b" * 40, kind, False, text, 0)
    chunks = chunk(file, parse(path, kind, text.encode()) if kind in CODE else None)
    lines = split_lines(text)
    covered: set[int] = set()
    for piece in chunks:
        assert piece.text.split("\n") == lines[piece.start_line - 1 : piece.end_line]
        covered.update(range(piece.start_line, piece.end_line + 1))
    lost = [line for number, line in enumerate(lines, 1) if number not in covered and any(map(str.isalnum, line))]
    assert lost == []
    assert len({piece.id for piece in chunks}) == len(chunks)
    return chunks


def shown(chunks: list[ChunkIR]) -> list[tuple[str | None, int, int]]:
    return [
        (piece.symbol.partition("::")[2] if piece.symbol else None, piece.start_line, piece.end_line)
        for piece in chunks
    ]


CLASS = """\
import json

LIMIT = 20


# Why this exists.
@dataclass
class Shop:
    \"\"\"One shop.\"\"\"

    name: str

    # Sells a thing.
    def sell(self, thing):
        return thing

    def close(self):
        return json.dumps(self)


def run():
    Shop().sell(1)


run()
"""


def test_a_small_class_stays_whole_and_comments_stay_with_their_symbol() -> None:
    assert shown(cut("shop.py", CLASS)) == [("<module>", 1, 3), ("Shop", 6, 18), ("run", 21, 22), ("<module>", 25, 25)]


def test_a_large_class_is_cut_into_its_methods() -> None:
    body = "".join(f"        step_{n} = {n}\n" for n in range(100))
    chunks = cut("shop.py", CLASS.replace("        return thing\n", f"{body}        return thing\n"))
    assert shown(chunks) == [
        ("<module>", 1, 3),
        ("Shop", 6, 11),
        ("Shop.sell", 13, 115),
        ("Shop.close", 117, 118),
        ("run", 121, 122),
        ("<module>", 125, 125),
    ]
    header = chunks[1]
    assert "def close(self)" in header.embed_text
    assert "close" in header.search_text.split()
    assert "close" not in header.text


def test_what_is_long_is_split_with_a_few_lines_in_common() -> None:
    chunks = cut("shop.py", "def run():\n" + "".join(f"    first_value_{n} = compute({n})\n" for n in range(500)))
    assert len(chunks) > 3
    assert {piece.symbol for piece in chunks} == {"shop.py::run"}
    assert all(len(piece.embed_text) <= 4000 for piece in chunks)
    assert all(after.start_line == before.end_line - 2 for before, after in pairwise(chunks))


def test_a_long_line_is_searchable_whole_and_embedded_in_part() -> None:
    line = "words = '" + "alpha " * 800 + "omega'"
    (chunk,) = cut("a.py", line + "\n")
    assert chunk.text == line
    assert "omega" in chunk.search_text
    assert len(chunk.embed_text) == 4000


def test_long_lines_one_after_the_other_all_get_a_place() -> None:
    assert len(cut("data.csv", "".join(f"{'x1,' * 1200}{n}\n" for n in range(9)))) == 9


def test_markdown_is_cut_at_headings_but_not_inside_of_code() -> None:
    text = "intro\n\n# One\ntext\n```sh\n# a comment\n```\n## Two\nmore\n#hashtag\n"
    assert shown(cut("README.md", text)) == [(None, 1, 1), (None, 3, 7), (None, 8, 10)]


def test_a_chunk_says_where_it_is_from() -> None:
    chunk = cut("web/shop.py", CLASS)[1]
    assert chunk.embed_text.startswith("web/shop.py Shop (class)\n# Why this exists.")
    assert set(index_terms("web/shop.py Shop")) <= set(chunk.search_text.split())


def test_nothing_comes_out_of_nothing() -> None:
    assert cut("a.py", "") == cut("a.txt", "\n\n \n") == cut("a.json", "{}\n") == []


def test_members_that_share_a_line_are_not_lost() -> None:
    cut("a.ts", "class A { one() {} two() {} }\nconst a = 1, b = 2; function c() {}\n" * 40)
    cut("b.ts", "export const http = {\n  get() {},\n" + "  // note\n" * 200 + "  post() {},\n};\n")
