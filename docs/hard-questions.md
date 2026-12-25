# Hard questions

What a sceptical reader would ask, answered as briefly as honesty allows.

**1. Why not simply ask a large model in the editor?**
Often you should. A large hosted model that can search the repository by itself will find more. Blast Radius is for the
case in which code and tickets may not leave the building, and in which somebody has to put their name under the answer.
It produces one document with numbered evidence, a record of how it came about, and a decision.

**2. Does the code graph make the search better?**
It could not be shown. On 115 changes to three public repositories, the share of edited files among the first ten rises
by 4 to 5 points, every time. On the demo repository it falls by 5 to 6. None of this passes the rule that was written
down first. Some side comparisons do pass it, for example Hono without its documentation, but among so many a few always
will. And there is a baseline to be humble about: for Requests, a list of the files that change most often, made without
reading the ticket, beats every search on the first five places. The graph earns its place elsewhere: it knows who uses
a function, which the check and the "worth checking" list are made from. [All results](../evals/results/README.md)

**3. Who wrote the test cases?**
For the demo repository the same AI agent that wrote the engine, so those numbers only show whether something has
broken. For Flask, Requests and Hono, other people wrote the code and the tickets. The rules were committed before the
search existed, and [the protocol](evals.md#who-had-seen-what) says what had been seen before the first run.

**4. "Files that the commit edited" is not the same as impact, is it?**
No. A file that has to be checked and turns out to be fine counts as a miss. That works against the graph, whose job is
to find such files. It is the only answer key that nobody had to write by hand.

**5. Is Neo4j not too much for a few thousand nodes?**
For one small repository, yes. [Decision 2](adr/002-neo4j.md) says what it brings and what it costs.

**6. Does a flow with six steps need LangGraph?**
The order of the steps does not. Waiting does: a brief can lie there for days, and the computer may be switched off in
between. LangGraph saves the state after every step, pauses for the decision, and goes on where it stopped. The demo
kills the API while a brief is waiting, to show exactly that. The price is a dependency that changes quickly, so its
version is pinned.

**7. How good are the judgements of such a small model?**
Not measured yet on enough cases. [The rule for it](evals.md#the-models-judgement) is written down, and the numbers will be
added whatever they are. On the eight tickets that were used during development, the model put the right pieces first no
more often than the search did by itself.

**8. What does the check really check?**
That every file and name in the plan exists, that everything marked "most likely to change" has a step, and that direct users of the
edited code were looked at. It does not check whether the plan is right. [Decision 3](adr/003-the-check-is-code.md)

**9. Would this pass in a regulated company?**
Not as it is. It shows the mechanics: whoever makes the plan does not approve it, every brief names its model, prompts
and commit, decisions go into a log that shows changes, and nothing leaves the computer. It has no login, no roles, no
rules for how long things are kept, and nobody has validated it.

**10. What breaks first in a large repository?**
Indexing time, because every piece of code goes through the embedding model once. There is a limit of 20,000 files.
Only Python, JavaScript and TypeScript are parsed; everything else is found by its text alone. And calls that are only
decided while the program runs do not appear in the graph. In the evals, between 67%
(Flask) and 87% (Requests) of all calls and references could be tied to their target.

**11. Where are the AWS and serverless parts?**
On paper only: [decision 1](adr/001-everything-on-one-computer.md) maps every part to AWS and names the limits that
would hurt. Nothing was deployed.

**12. Why is there no badge from a build server?**
Because the project depends on no hosted service, and that includes the one that would run the tests. `npm test` runs
them on your computer.

**13. How much of this was written by an AI?**
Nearly all of the code, tests and texts, by a coding agent, under the direction of the owner. The commits say so.
