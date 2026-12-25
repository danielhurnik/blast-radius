# Blast Radius

Paste a ticket and point it at a git repository. Blast Radius answers with a brief: which code most likely changes, what
depends on it, what could go wrong, and a plan that a person approves or sends back. Every statement points to a line of
code. Everything runs on your own computer, the language model included.

**[Watch a recorded run in the browser](https://danielhurnik.github.io/blast-radius/)**. It is the real page, playing back
what the real program said. To use it on your own tickets, [run it](#run-it).

![A ticket is analysed: the search finds files, the code graph adds what depends on them, a small model judges each piece, a check finds a wrong file name, and a person decides](docs/media/demo.png)

*Recorded with `npm run demo:capture` on 25 December 2026: a real run with gemma3:4b on a Radeon RX 6600 XT. Waiting
times are cut; the page shows the measured ones.*

## Does the code graph help?

The search was measured on real changes. For every case it gets the ticket and the state of the code before the change,
and the question is how many of the files that the change then edited are among its first ten.

<!-- evals:start -->

| Cases from | Cases | Text search | With the graph | Difference (95% interval) | Verdict |
|---|--:|--:|--:|--:|---|
| Hono (commit messages, written after the change) | 60 | 0.632 | 0.668 | +0.037 (+0.002 to +0.076) | no detectable difference |
| Requests (GitHub issues, collected by SWE-bench) | 44 | 0.832 | 0.880 | +0.048 (−0.011 to +0.107) | no detectable difference |
| Flask (GitHub issues, collected by SWE-bench) | 11 | 0.729 | 0.770 | +0.041 (0 to +0.100) | no detectable difference |
| Larkspur Ledger, tickets as somebody would report them (written before the change, by this project) | 20 | 0.667 | 0.614 | −0.054 (−0.172 to +0.026) | no detectable difference |
| Larkspur Ledger, tickets as a developer would write them (written before the change, by this project) | 20 | 0.809 | 0.752 | −0.057 (−0.133 to +0.008) | no detectable difference |
<!-- evals:end -->

**Not proven.** In the three repositories that strangers wrote, the graph finds 4 to 5 points more of the edited files,
and in the demo repository 5 to 6 points fewer. By the rule that was fixed beforehand, none of these differences is
larger than chance. "Files that were edited" stands in for "files that are affected", and a file that only had to
be checked counts as a miss. [All results](evals/results/README.md) · [How they were measured](docs/evals.md), written
before the search existed

## What it shows, and where to look

| | Code | See it happen |
|---|---|---|
| **LangGraph**: a run pauses for a person, for days if need be, and survives a crash | [`agent/`](services/engine/src/blast_radius/agent) | `npm run demo:crash` kills the API and goes on |
| **Neo4j and Cypher**: who calls, imports and uses what | [`graph/queries.py`](services/engine/src/blast_radius/graph/queries.py) | "Queries" below every run shows the Cypher that ran |
| **RAG**: full text and vector search, fused, then re-ranked by the graph | [`retrieval/`](services/engine/src/blast_radius/retrieval) | `npm run eval` |
| **Citations that are checked**: names that do not exist send the plan back | [`agent/critic.py`](services/engine/src/blast_radius/agent/critic.py) | `npm run demo` |
| **Sign-off**: a decision and an audit log that shows later changes | [`storage/audit.py`](services/engine/src/blast_radius/storage/audit.py) | `npm run blast audit` |
| **Traces**: every step, model call and query with its time | [`tracing/`](services/engine/src/blast_radius/tracing) | "Trace" below every run |
| **React and TypeScript**: the page is computed from typed events | [`apps/web`](apps/web/src/run/state.ts), [`libs`](libs) | `npm start` |
| **Nx**: a change to a Python model checks the TypeScript that uses it | [`nx.json`](nx.json) | `npm run affected` |
| **A2A**: another agent asks for a brief, and still a person approves it | [`a2a/`](services/engine/src/blast_radius/a2a) | `npm run blast ask ticket.txt` |
| **Nothing leaves the computer** | [`runtime/egress.py`](services/engine/src/blast_radius/runtime/egress.py) | `npm run doctor` |

**Not shown.** Nothing here was deployed to AWS. [Decision 1](docs/adr/001-everything-on-one-computer.md) is a design on
paper. LangWatch is not used; the traces follow OpenTelemetry's conventions, but no other tool has read them. It was built
and tested on Windows 11 only.

## Run it

You need Windows 11, [Node](https://nodejs.org) 22.12 or newer, [Python 3.12](https://www.python.org/downloads/),
[Git](https://git-scm.com), Java 17 or 21 ([for example from Adoptium](https://adoptium.net)), and
[Ollama](https://ollama.com/download) with two models:

```powershell
ollama pull gemma3:4b
ollama pull nomic-embed-text
```

Then, in this folder:

```powershell
npm run setup
npm run demo
```

`setup` downloads 270 MB, takes a minute or two on a fast connection, and puts everything into this folder. The demo opens a page
and plays by itself for about three minutes. Press any key on the page to take over. Afterwards `npm start` opens it for
your own tickets and repositories, or double-click `Run-Demo.cmd` instead of typing anything.

| | |
|---|---|
| `npm run demo -- --scripted` | the demo without Ollama; the answers are canned, and marked as such everywhere |
| `npm run blast index C:\path\to\repository` | index a repository of your own |
| `npm run doctor` | check what is missing |
| `npm run replay` | build the page that plays the recording in [`docs/replay`](docs/replay) without any server |
| `npm run stop` | end everything that was left running |
| `npm run reset` | delete everything that was stored |

A graphics card with 6 GB or more is recommended. Without one it works, but a brief takes minutes.

## How it works

```mermaid
flowchart LR
  ticket([Ticket]) --> search
  subgraph engine [Engine, Python]
    direction LR
    search[Search<br>full text + vectors] --> walk[Walk along<br>the code graph] --> analyse[Judge each piece<br>of evidence] --> plan[Plan] --> check{Check<br>by code}
    check -- names that do not exist --> plan
    check --> pause[Pause]
    pause -- sent back with a reason --> plan
  end
  pause -- approved --> brief([Brief])
  person((Person)) --- pause
  neo4j[(Neo4j<br>graph, text, vectors)] --- search
  neo4j --- walk
  ollama[Ollama<br>gemma3:4b] --- analyse
  ollama --- plan
  git[(Git repository)] -- index one commit --> neo4j
```

1. **Index.** One commit is read through git, without checking anything out. Tree-sitter finds functions, classes,
   calls and imports. Neo4j stores them with the text and its vectors.
2. **Search.** Two text searches find where the ticket enters the code, and the graph goes on from there. No model takes
   part, so the same ticket gives the same list.
3. **Judge and plan.** A model with four billion parameters looks at up to twelve numbered pieces of code, one at a time,
   and says for each whether it has to change. Then it writes a plan that may only refer to those numbers.
4. **Check.** Code compares the plan with the graph. A name that does not exist sends the plan back.
5. **Decide.** A person approves the brief or sends it back with a reason. Both go into the audit log.

The demo works on [Larkspur Ledger](fixtures/ledger), an invoicing application with 43 commits that was written for this
purpose. During the demo one wrong file name is planted in a plan, so that the check has something to find. The page says
so when it happens.

## Limits

- The model is small and sometimes wrong. The check finds invented names, not bad ideas.
- Only Python, JavaScript and TypeScript are parsed. Other files are found by their text.
- Calls that are only decided while the program runs are missing from the graph.
- One person, one computer, one run at a time. There is no login.

## More

- Decisions: [one computer, and what AWS would change](docs/adr/001-everything-on-one-computer.md) ·
  [why Neo4j](docs/adr/002-neo4j.md) · [why the check is code](docs/adr/003-the-check-is-code.md) ·
  [how text and graph are combined](docs/adr/004-text-first-then-the-graph.md) ·
  [other agents](docs/adr/005-other-agents-may-ask.md) ·
  [one piece at a time](docs/adr/006-one-piece-at-a-time.md)
- [Threat model](docs/threat-model.md) · [What is stored, and how to delete it](docs/data-handling.md) ·
  [Hard questions](docs/hard-questions.md)

## How this was built

By an AI coding agent under the direction of [danielhurnik](https://github.com/danielhurnik), who chose the task, the
limits and what to leave out. The history shows the order: the rules for the evals first, then the demo repository and
its tickets, then the engine.

[MIT licence](LICENSE)
