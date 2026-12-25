# 4. Text search finds the entrance, the graph goes on from there

Accepted, December 2026.

## The question

A ticket is text. The graph knows who calls whom, but it does not know where to begin. How should the two be combined?

## Decision

1. **Two independent text searches.** BM25 over names, comments and code finds the words of the ticket. Vector search
   finds code that is about the same thing in other words.
2. **Reciprocal rank fusion** (k = 60) merges the two lists. It uses only positions, because the scores of the two
   searches cannot be compared.
3. **The graph walks from the first ten files**, at most two steps, towards what uses them and towards what they use.
   Every edge counts less when many others share its ends, so a helper that everybody calls does not pull everybody in.
4. **The text searches and the walk count the same** when the final score is added up. Every step of the walk costs at
   least half, so in practice it contributes less than the text.

The graph is not a third list in the fusion. Its result is made from the first two, so it would count their opinion
twice.

There is no language model in this part. The same ticket on the same commit gives the same list, which is what makes it
possible to measure it.

## Does it help?

That is an empirical question. The [protocol](../evals.md) was committed before the retriever existed, and the
[results](../../evals/results/README.md) are published however they turn out. All parameters are in
[one file](../../services/engine/src/blast_radius/retrieval/defaults.toml), whose hash is printed with every result.

## What was left out

- **A model that re-ranks the list.** It might well help. It would also make every measurement depend on a model, and
  cost seconds per ticket on this hardware.
- **Rewriting the ticket with a model first**, for the same reasons.
