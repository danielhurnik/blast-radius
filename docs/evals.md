# How retrieval is evaluated

This protocol was written and committed on 24 December 2026, before any retrieval code existed. The git
history shows the order: this file, then the demo repository and its tickets, then the retriever.
Anything changed later is listed under [Changes to the protocol](#changes-to-the-protocol).

## The question

Blast Radius gets a ticket and a repository and ranks the files the change is likely to touch. The eval asks:

> Does following the code graph (who calls, imports or references what) improve that ranking over text search alone?

It measures retrieval only. No LLM is involved in these numbers.

## Ground truth, and what it cannot tell you

For every case there is a real commit. The **expected set** is every file that commit edited and that already
existed in the parent commit. The retriever sees the parent snapshot and the ticket text, never the commit.

This is a proxy. "Files the change edited" is not the same as "files the change affects": a dependent that needed
no edit counts as a miss when the retriever returns it, even if a reviewer would have wanted to look at it.
That works against the graph rankers, which exist to surface dependents. Read the results with that in mind.

One universe is used on both sides: every indexed file, including config, SQL, styles and docs. A second cut
restricted to code files is reported separately, with every ranker's list filtered before the cut-off.

## Datasets

| Set | Who wrote the code | Who wrote the tickets | Use |
|---|---|---|---|
| Larkspur Ledger (`fixtures/ledger`) | this project | this project, before the change was made | offline regression set and demo; **not** evidence of quality |
| Independent sets | strangers | strangers | the only basis for a comparative claim |

Larkspur Ledger was written from the product brief in [`fixtures/ledger/BRIEF.md`](../fixtures/ledger/BRIEF.md).
Its authors were not shown the retrieval design. Its cases are split:

- **dev** (8 cases): the only cases that demos, tests and debugging may look at;
- **held-out** (20 cases): scored by the eval command only.

The declared mix, fixed before the cases were written:

| Kind of change | Share | dev | held-out |
|---|---|---|---|
| One file | 40% | 3 | 8 |
| A changed contract whose callers must follow | 25% | 2 | 5 |
| Cross-cutting, including config or styles | 20% | 2 | 4 |
| Linked by strings or indirection, or a shared helper whose callers need no edit | 15% | 1 | 3 |

Independent sets are never downloaded by the demo, the tests or a normal setup. Fetching them is a separate,
explicit command, and only a manifest (repository, commit ids, expected files, hashes) is stored in this repository.

### Choosing cases from a commit history

The rule is code, not judgement. Starting from a pinned commit and walking back, a commit becomes a case when it:

- has exactly one parent;
- edited between 1 and 20 files that existed in the parent, at least one of them code;
- is not a revert, a version bump or a release commit;
- has a message with at least 5 content words left after stripping.

Stripping works by pattern and never looks at the answer: path-like tokens, words ending in a known file
extension, dotted module paths, the scope in `type(scope):`, trailers and issue numbers. Every exclusion is counted
by reason. Commit messages are written after the fact by the person who made the change, so these cases are labelled
"commit messages, written after the change" wherever they appear.

A case is tagged **localized** when the remaining text still contains the stem of an expected file or the name of
a symbol defined in one. Results are reported for all cases and for the non-localized ones.

## Rankers

| Ranker | Seeds | Graph expansion |
|---|---|---|
| `vector` | embedding similarity | off |
| `vector+graph` | embedding similarity | on |
| `lexical` | BM25 over code, symbols and paths | off |
| `lexical+graph` | BM25 over code, symbols and paths | on |
| `hybrid` | both, fused | off |
| `hybrid+graph` | both, fused | on (this is what the product uses) |

There is no graph-only ranker: a ticket is text, so something has to turn it into a starting point in the graph.
Two floors are printed beside them: a random ranking, computed analytically, and a churn ranking that orders files
by how many commits had touched them, up to and including the parent commit.

## Metrics

- **Primary metric:** recall at 10, with the denominator capped at 10.
- **Primary comparison:** `hybrid+graph` minus `hybrid`, paired by case.
- Secondary comparisons: `vector+graph` minus `vector`, and `lexical+graph` minus `lexical`.
- Also reported: recall at 5, hit at 1, MRR, nDCG at 10.

Each comparison is reported as the mean paired difference with a paired bootstrap 95% interval (10,000 resamples,
fixed seed), a sign-flip permutation p-value and win / tie / loss counts. When the interval includes zero the report
says "no detectable difference". Results are never pooled across repositories.

Two diagnostics separate the causes of a miss:

- **seed recall**: was any expected file among the starting points at all;
- **oracle seeds**: starting from the one edited file with the largest diff, how many of the other edited files does
  each direction of the graph reach, compared with embedding neighbours and with files in the same directory.

## The model's judgement

This part was written on 25 December 2026, after the first run of the search and before the first run of the model.

The numbers above are about the search. A second eval, `npm run eval -- --judgement`, asks:

> Of the pieces of code that the search hands over, does the model put the right ones first more often than the search
> did by itself?

It uses the same cases. For each one the product searches, the model judges every piece and writes a plan, and the
check sends that plan back where it has to, exactly as in a run until its first brief. A piece is right if the real
commit edited its file.

- **Primary metric:** the share of right pairs. Take one piece that is right and one that is not: which one stands
  higher? A coin gets 50%. Cases where all pieces are right, or none, have no such pair and are left out; their number
  is shown.
- **Primary comparison:** the order that the product makes of search and model, minus the order of the search, paired by
  case, with the same interval, p-value and words as above. Differences are counted in tenths of a percentage point.
- Also reported: how often the first piece is right, the share of right ones among the three called "most likely to
  change" and among those called "not affected", how many plans pass the check, and the median time.
- An answer that cannot be used leaves the order of the search as it was, and counts as no plan.

The way of asking was chosen on the dev tickets of the demo repository and on 30 commits of Hono that are older than its
60 cases, as [decision 6](adr/006-one-piece-at-a-time.md) tells. So for Hono this is a test on new commits of a
repository that had a part in the choice. Flask and Requests had none.

Whether a plan is any good is not measured. That would need people.

## Keeping it honest

- Every retrieval parameter lives in one file, `retrieval/defaults.toml`, chosen before the first held-out run and not
  tuned on held-out cases.
- Every eval run appends a line to `evals/results/runlog.jsonl`: time, code commit, parameter hash, dataset hash and
  split. The report prints how many held-out runs there have been and whether the parameters changed after the first.
- Every table is generated from the results file and printed with its number of cases, corpus size, mean expected-set
  size, the share of call sites the parser could resolve, and the embedding model's digest.
- The table is published whichever ranker comes out ahead.

## Who had seen what

The code, the demo repository and its tickets were written by an AI coding agent, in several separate sessions. The one
that wrote the ranking finished it, with its parameters, on 24 December 2026 at 22:44. Nothing that decides an order has
been changed in it since; later edits of the same files added tracing, queries for the checker, and a change to what is
cached. The hash of the parameters, `065b1965c990`, is printed with every result.

**Larkspur Ledger is not a blind test.**

- The sessions that wrote the repository, its tickets and the 28 changes were told not to open any other file of this
  project. They ran on the same computer, so this was an instruction and not a barrier.
- Parts of the engine were written at the same time as the 28 changes.
- The session that wrote the ranking checked the repository too. It has read 6 of the 20 held-out tickets (T11, T12,
  T15, T17, T18 and T19), the plan for all 28 changes, and the list of files that each of them edited.

**The independent sets were not chosen by hand**, but parts of them were on screen before the first run, all of it after
the ranking was finished: the subjects of 15 of the 60 commits of Hono, the beginning of 2 of the 44 issues of Requests,
and the lists of edited files of all 11 cases of Flask and one of Hono. A search through the records of all sessions
found nothing else.

**The parsers were tried on the source code of all four repositories** while they were written, at their newest commits:
how many files can be read, how many calls find their target, and whether hand-picked targets are the right ones. No
ticket, issue or commit was looked at for that, and no parameter of the search was changed because of it.

## Changes to the protocol

Everything in this list was decided on 25 December 2026, before anything had been scored.

1. **The independent sets were chosen.** Flask and Requests, with the GitHub issues that
   [SWE-bench](https://www.swebench.com) collected for them: all 11 and all 44 cases of its test split. Hono, with its
   own commit messages: the 60 newest commits that pass the rules, counting back from the pinned commit. The lists are
   in [`evals/datasets`](../evals/datasets), without any code or text.
2. **What SWE-bench records is taken as it is.** Its patches leave out files such as Flask's changelog, although the
   real change edited them.
3. **The tickets of Larkspur Ledger come in two wordings**, one as somebody would report the problem and one as a
   developer would write it down. Both are scored, as two sets with the same commits.
4. **The expected set is made of files that were modified and are indexed.** Deleted and renamed files do not count.
   Files that are not indexed, such as pictures, cannot be found by any ranker. Reports say how many there were.
5. **Recall at 5 has its denominator capped at 5**, as recall at 10 has it capped at 10.
6. **A commit counts as a release** when its subject is only a version number, starts with "bump", or has "release" or
   "version" together with a number like 1.2. The first form of this rule would also have dropped commits such as
   "release the lock". It was narrowed after reading 30 commit subjects of Hono.
7. **Localized** ignores upper and lower case, and names of one or two letters.
8. **The p-value is exact.** It goes through all ways to flip the signs, instead of drawing some of them.
9. **In the oracle diagnostic, embedding neighbours get as many files as the graph reached** in the same case, so that
   both are judged by the same number of files.
10. **"Better" and "worse" also need a p-value of at most 0.05**, besides an interval without zero. With few cases the
    interval alone is too sure of itself. In 400 simulated reports about a graph that does nothing, it called at least
    one of the five main comparisons better or worse in 143; with both conditions it was 60.
11. **File hints are removed from the whole commit message**, not only from its subject. Squashed commits list the
    subjects of their parts, with the scope. Names with something attached, such as `app.ts:42`, go as well. The 60
    cases of Hono stayed the same, and 12 of their texts changed.
12. **MRR looks at the first 50 files only**, for every ranker and for the random floor. The lists with the graph are
    longer than those without, and a right file at place 70 would have counted for one and not for the other.
13. **A commit is also a revert when its body says "This reverts commit"** and a commit id. The 60 cases of Hono stayed
    the same.
