"""Writes the published results as Markdown. Nobody types a number into a document, and a test compares the two."""

from __future__ import annotations

import re
from collections.abc import Sequence

from blast_radius.errors import Invalid
from blast_radius.evals.judgement import JudgementReport
from blast_radius.evals.report import CONTRASTS, counted, signed
from blast_radius.evals.reports import load_judgements, load_published
from blast_radius.models.domain import EvalCut, EvalReport, Ranker
from blast_radius.paths import Paths

_BLOCK = re.compile(r"(?<=<!-- evals:start -->\n).*?(?=<!-- evals:end -->)", re.DOTALL)

_NAMES: dict[Ranker, str] = {
    "vector": "vector",
    "vector+graph": "vector + graph",
    "lexical": "lexical",
    "lexical+graph": "lexical + graph",
    "hybrid": "hybrid",
    "hybrid+graph": "hybrid + graph",
    "churn": "most often changed first",
    "random": "random order",
}
_CUTS = {
    "all": "All cases",
    "not_localized": "Only tickets that do not name an edited file or a symbol in one",
    "code_only": "Only code files",
}
_WAYS = {
    "dependents": "files that use it, two steps",
    "dependencies": "files it uses, two steps",
    "either": "both",
    "similar": "as many files with the most similar code",
    "same_folder": "files in the same folder",
}
_ORIGINS = {
    "public": "Code and tickets were written by strangers.",
    "demo": "This project wrote the code and the tickets itself. This is a regression test and no evidence of quality.",
    "own": "A repository on this computer.",
}


def write_tables(paths: Paths) -> None:
    reports, judgements = load_published(paths), load_judgements(paths)
    paths.published_evals.mkdir(parents=True, exist_ok=True)
    (paths.published_evals / "README.md").write_text(results_page(reports, judgements), encoding="utf-8", newline="\n")
    readme = paths.root / "README.md"
    readme.write_text(with_summary(readme.read_text(encoding="utf-8"), reports), encoding="utf-8", newline="\n")


def with_summary(document: str, reports: Sequence[EvalReport]) -> str:
    if len(_BLOCK.findall(document)) != 1:
        raise Invalid("The README needs one line `<!-- evals:start -->` and one line `<!-- evals:end -->`.")
    return _BLOCK.sub(lambda _: f"\n{summary(reports)}\n", document)


def summary(reports: Sequence[EvalReport]) -> str:
    """One line per set of cases: the question that the evals were made for."""
    lines = []
    for report in reports:
        cut = report.cuts[0]
        contrast = cut.contrasts[0]
        recall = {row.ranker: row.recall_at_10 for row in cut.rows}
        difference = f"{signed(contrast.mean_difference)} ({signed(contrast.ci_low)} to {signed(contrast.ci_high)})"
        lines.append(
            f"| {report.dataset.title} ({report.dataset.ticket_source}) | {cut.cases} | "
            f"{recall[contrast.baseline]:.3f} | {recall[contrast.treatment]:.3f} | {difference} | {contrast.verdict} |"
        )
    return "\n".join(
        [
            "| Cases from | Cases | Text search | With the graph | Difference (95% interval) | Verdict |",
            "|---|--:|--:|--:|--:|---|",
            *lines,
        ]
    )


def results_page(reports: Sequence[EvalReport], judgements: Sequence[JudgementReport]) -> str:
    parts = [
        "# Results",
        "Made by `npm run eval` from the `*.report.json` files in this folder. Do not edit it by hand.\n"
        "[docs/evals.md](../../docs/evals.md) says how this is measured and what it cannot tell.",
        "Recall at 10 is the share of the files edited by the real change that are among the first ten. A file that is "
        "affected by the change but needed no edit counts as a miss.",
        summary(reports),
        "This table is about the question that the evals were made for. The sections below go into detail, and they "
        "hold so many comparisons that chance alone would make a few of them look clear.",
        *([on_the_model(judgements)] if judgements else []),
        *(_section(report) for report in reports),
    ]
    return "\n\n".join(parts) + "\n"


def on_the_model(reports: Sequence[JudgementReport]) -> str:
    """Whether the judgement of the model is worth its time. Everything above and below is without it."""
    comparison, details = [], []
    for report in reports:
        (search, product), found = report.pairs, report.difference
        comparison.append(
            f"| {report.title} | {len(report.comparable)} of {len(report.cases)} | {search:.0%} | {product:.0%} | "
            f"{_points(found.mean_difference)} ({_points(found.ci_low)} to {_points(found.ci_high)}) | "
            f"{found.verdict} |"
        )
        (first, first_with), done = report.first_is_right, len(report.cases)
        details.append(
            f"| {report.title} | {first:.0%} | {first_with:.0%} | {report.marked_right:.0%} | "
            f"{report.dismissed_right:.0%} | {report.plans('at once')} / {report.plans('after a correction')} / "
            f"{report.plans('never') + report.plans('no plan')} of {done} | {report.seconds:.0f} s |"
        )
    newest = reports[0]
    return "\n".join(
        [
            "## What the model adds",
            "",
            "The search hands over up to twelve pieces of code, and the model judges them. Of one piece whose file the "
            "commit edited and one whose file it did not, which one stands higher? A coin gets 50%.",
            "",
            "| Cases from | Cases with such a pair | Search alone | With the model | Difference (95% interval) | "
            "Verdict |",
            "|---|--:|--:|--:|--:|---|",
            *comparison,
            "",
            "| Cases from | First is right, search | First is right, with the model | Edited, of the three marked | "
            "Edited, of those called not affected | Plan passes at once / after a correction / not | "
            "Time per ticket |",
            "|---|--:|--:|--:|--:|--:|--:|",
            *details,
            "",
            f"{newest.model} `{(newest.model_digest or 'unknown')[:12]}`, prompts `{newest.prompt_version}`, "
            f"code `{newest.code_commit[:12]}`{' with uncommitted changes' if newest.code_dirty else ''}, "
            f"measured {newest.created_at:%d %B %Y}. A plan passes when every name in it exists and every piece marked "
            "as an edit has a step. That does not make it a good plan.",
        ]
    )


def _points(share: float) -> str:
    """Percentage points, with a sign."""
    return f"{'+' if share > 0 else '\u2212' if share < 0 else ''}{abs(100 * share):.1f}"


def _section(report: EvalReport) -> str:
    dataset = report.dataset
    facts = [
        f"{counted(dataset.cases, 'case')}, tickets: {dataset.ticket_source}.",
        f"{dataset.corpus_files_mean:.0f} indexed files on average, {dataset.expected_files_mean:.1f} of them edited.",
        f"The parser could tie {dataset.sites_resolved_share:.0%} of all calls and references to their target.",
        f"Parameters `{report.config_hash}`, {report.embedding_model} `{(report.embedding_digest or 'unknown')[:12]}`, "
        f"code `{report.code_commit[:12]}`{' with uncommitted changes' if report.code_dirty else ''}, "
        f"measured {report.created_at:%d %B %Y}.",
    ]
    if dataset.not_indexed:
        facts.append(f"Not counted, because they are not indexed: {counted(dataset.not_indexed, 'edited file')}.")
    if dataset.excluded:
        reasons = ", ".join(f"{reason} ({count})" for reason, count in dataset.excluded.items())
        facts.append(f"Left out by the rules: {reasons}.")
    return "\n\n".join(
        [
            f"## {dataset.title}",
            _ORIGINS[dataset.origin],
            "\n".join(f"- {sentence}" for sentence in report.statement),
            *(_cut(cut) for cut in report.cuts),
            _diagnostics(report),
            "\n".join(f"- {fact}" for fact in facts),
        ]
    )


def _cut(cut: EvalCut) -> str:
    rows = [
        f"| {_NAMES[row.ranker]} | {row.recall_at_10:.3f} | {row.recall_at_5:.3f} | {row.hit_at_1:.3f} | "
        f"{row.mrr:.3f} | {row.ndcg_at_10:.3f} |"
        for row in cut.rows
    ]
    contrasts = [
        f"| {_NAMES[found.baseline]} | {signed(found.mean_difference)} | "
        f"{signed(found.ci_low)} to {signed(found.ci_high)} | "
        f"{'< 0.001' if found.p_value < 0.001 else f'{found.p_value:.3f}'} | "
        f"{found.wins} / {found.ties} / {found.losses} | {found.verdict} |"
        for found in cut.contrasts
    ]
    return "\n".join(
        [
            f"### {_CUTS[cut.name]} ({cut.cases})",
            "",
            "| Ranker | Recall at 10 | Recall at 5 | First is right | MRR | nDCG at 10 |",
            "|---|--:|--:|--:|--:|--:|",
            *rows,
            "",
            "| What the graph adds to | Recall at 10 | 95% interval | p | Better / same / worse | Verdict |",
            "|---|--:|--:|--:|--:|---|",
            *contrasts,
        ]
    )


def _diagnostics(report: EvalReport) -> str:
    found = report.diagnostics
    starts = ", ".join(f"{_NAMES[baseline]} {found.entry_points[baseline]:.0%}" for baseline, _ in CONTRASTS)
    lines = [
        "### Where misses come from",
        "",
        f"Cases with an edited file among the ten files from which the graph walk starts: {starts}.",
    ]
    if found.reach:
        lines += [
            "",
            f"If one right file were known, in the {counted(found.reach_cases, 'case')} with more than one:",
            "",
            "| Looking at | Leads to this share of the other edited files | Files looked at |",
            "|---|--:|--:|",
            *(f"| {_WAYS[reach.way]} | {reach.found:.0%} | {reach.files:.0f} |" for reach in found.reach),
        ]
    return "\n".join(lines)
