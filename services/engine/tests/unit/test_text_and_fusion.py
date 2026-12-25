from __future__ import annotations

import random
import string

import pytest

from blast_radius.retrieval.fuse import blend, graph_mass, reciprocal_rank_fusion, seed_weights
from blast_radius.retrieval.text import index_terms, lucene_query, searchable, split_identifier, ticket_terms


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("get_user_by_id", ["get", "user", "by", "id"]),
        ("getUserById", ["get", "user", "by", "id"]),
        ("HTTPServer2", ["http", "server"]),
        ("PARSE_CONFIG", ["parse", "config"]),
        ("__init__", ["init"]),
        ("utf8", ["utf"]),
        ("příliš_žluťoučký", ["příliš", "žluťoučký"]),
        ("2026", []),
        ("_", []),
    ],
)
def test_split_identifier(name: str, words: list[str]) -> None:
    assert split_identifier(name) == words


def test_identifiers_are_indexed_whole_and_in_parts() -> None:
    assert list(index_terms("self.repo.saveInvoice(x)")) == ["self", "repo", "saveinvoice", "save", "invoice"]
    assert searchable("src/b2_total.py", "def totalOf(): ...") == "src b2_total total py def totalof total of"


def test_ticket_and_code_meet_in_the_middle() -> None:
    ticket = {word for term in ticket_terms("Rounding of invoice totals is wrong") for word in term.search}
    code = set(index_terms("def round_invoice_total(lines): ..."))
    assert "invoice" in ticket & code


def test_ticket_terms_keep_positions_and_kinds() -> None:
    ticket = "The total in src/billing/invoice.py is wrong when applyDiscount runs twice."
    terms = {term.text: term for term in ticket_terms(ticket)}
    assert set(terms) == {"total", "src", "billing", "invoice", "py", "wrong", "applyDiscount", "runs", "twice"}
    assert terms["invoice"].kind == "path"
    assert terms["applyDiscount"].kind == "identifier"
    assert terms["wrong"].kind == "word"
    for term in terms.values():
        assert ticket[term.start : term.end] == term.text


def test_a_long_ticket_loses_prose_before_names() -> None:
    prose = " ".join(f"{a}{b}{a}{b}" for a in string.ascii_lowercase for b in "aeiou")
    query = lucene_query(ticket_terms(f"{prose} fails in parse_config"), 10)
    assert query is not None
    assert query.split()[:3] == ["parse_config", "parse", "config"]
    assert len(query.split()) == 10


def test_no_ticket_can_produce_lucene_syntax() -> None:
    rng = random.Random(7)
    alphabet = string.printable + 'čř→🙂+-&|!(){}[]^"~*?:\\/'
    for _ in range(300):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randrange(80)))
        query = lucene_query(ticket_terms(text), 64)
        if query is not None:
            assert all(character.isalnum() or character in "_ " for character in query), (text, query)
            assert not {"AND", "OR", "NOT", "TO"} & set(query.split())
    assert lucene_query(ticket_terms("???"), 64) is None


def test_fusion_rewards_agreement_and_breaks_ties_by_name() -> None:
    assert reciprocal_rank_fusion([["a", "b"], ["b", "c"]], 60) == ["b", "a", "c"]
    assert reciprocal_rank_fusion([["z"], ["y"]], 60) == ["y", "z"]
    assert reciprocal_rank_fusion([], 60) == []


def test_seed_weights_sum_to_one() -> None:
    weights = seed_weights(["a", "b", "c"])
    assert sum(weights.values()) == pytest.approx(1)
    assert weights["a"] == pytest.approx(2 * weights["b"]) == pytest.approx(3 * weights["c"])
    assert seed_weights([]) == {}


def test_beta_zero_is_exactly_the_text_ranking() -> None:
    """The comparison 'with graph minus without graph' only means something if nothing else differs."""
    ranking = [f"f{i:02}.py" for i in range(50)]
    weights = seed_weights(ranking)
    mass = graph_mass(weights, {"f00.py": {"new.py": 0.5, "f49.py": 0.9}})
    assert [file for file, _, _ in blend(weights, mass, 0.0)] == ranking


def test_graph_shares_add_up_over_entry_files() -> None:
    weights = {"a": 0.6, "b": 0.4}
    mass = graph_mass(weights, {"a": {"x": 0.5, "b": 0.1}, "b": {"x": 0.25}})
    assert mass == pytest.approx({"x": 0.6 * 0.5 + 0.4 * 0.25, "b": 0.06})
    order = blend(weights, mass, 0.5)
    assert [file for file, _, _ in order] == ["a", "b", "x"]
    assert order[1][1:] == pytest.approx((0.2, 0.03))
