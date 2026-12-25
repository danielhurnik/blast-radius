# What is stored, where, and how to get rid of it

Everything is in the folder `.local` of the project. Nothing is written anywhere else, and nothing is sent anywhere.

There is one exception, and only the author uses it: `npm run demo:capture` writes pictures into `docs/media` and a
recording into `docs/replay`. The published page plays that recording. It holds the demo repository, one run on it and
the results of the evals, and it is not saved if the name of the Windows account or its folder appears in it.

| File or folder in `.local` | What is in it | Deleted by |
|---|---|---|
| `data/blast.db` | tickets, briefs, what happened in every run | `npm run blast purge <run>` or "Delete run" on the page |
| | the audit log: who decided what and when, with the reasons they gave | only `npm run reset` |
| | vectors of pieces of code, so that indexing again is quick | `npm run reset` |
| `data/checkpoints.db` | the state of the agent, so that a run survives a crash: ticket, evidence, answers | with its run |
| `data/traces.db` | what the model was asked and answered, every database query, all timings | with its run |
| `neo4j/instance` | the code graph: names, connections, and pieces of code with secrets masked | `npm run reset` |
| `logs` | messages of the programs | by hand, at any time |
| `evals` | results for your own repositories, never part of a commit | by hand, at any time |

Deleting a run overwrites its text in the files; it is not only marked as free. Its rows in the audit log stay, or the
log would be worth nothing. They hold no ticket and no brief, only the hash of the brief. **They do hold the reasons that
a reviewer has typed**, so a reason is not the place for anything confidential.

Nothing is deleted by itself, and there is no backup.

## Keeping less

`BLAST_TRACE_CONTENT=0` in a file called `.env` keeps prompts, answers, query parameters and error messages out of the
trace. Timings, model names and the number of tokens stay.

## What can be shown later

For a review months afterwards, a brief and its row in the audit log name everything that led to it: the commit, the
digest of the model that was loaded, its seed, the version of the prompts, the hash of the search parameters, the hash of
the ticket, the result of the check, and whether the reviewer approved despite an open objection.

The search gives the same result for the same commit and the same ticket. The model does not promise that: another
graphics card or another version of Ollama can lead to other words, even with the same seed. So the brief itself is what
counts, and not the possibility of making it again.
