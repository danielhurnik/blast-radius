# 6. The model judges one piece of code at a time, and the search has a say in the result

Accepted, December 2026.

## The question

The search hands over twelve pieces of code. Which of them does the ticket want to change? The model that has to answer
has four billion parameters.

## How it was decided

Several ways of asking were compared on 30 commits of Hono, all of them older than the 60 that the evals use. A piece
counts as right if the real commit edited its file. The measure is the share of right pairs: of one piece that was
edited and one that was not, which one stands higher? A coin gets 50%.

| Order of the pieces | Right pairs | Compared with the search (95% interval) |
|---|--:|--:|
| as the search left them | 69% | |
| all twelve judged in one answer, together with the search | 76% | +7 points (+1 to +14) |
| one at a time, only yes or no, together with the search | 78% | +9 points (−2 to +20) |
| one at a time, first a reason, then yes or no, together with the search | **82%** | **+13 points (+6 to +21)** |
| the same, without the search | 79% | +10 points (−3 to +24) |

These commits were used to choose, so the numbers are too good to be an estimate for other tickets.

## Decision

- Every piece gets a question of its own. The model writes a reason first and then yes or no.
- It says yes to 72% of all pieces, so a yes alone means little. What counts is how much likelier the yes was than the
  no. That order and the order of the search are added up.
- **Only the first three are called "most likely to change".** On the 30 commits about one in three of them really was
  edited, and at least one was right for 80% of the tickets. That is why the brief does not say "has to change".
- What uses one of them, according to the graph, is worth checking, whatever the model says about it.

## A mistake on the way

The first comparison showed 87% right pairs. For pieces that the commit had changed, the excerpt had been cut around the
changed line, and for the others at the beginning, so the excerpt gave the answer away. The numbers above use the
excerpts that the product makes.
