# 5. Another agent may ask for a brief, but only a person can approve it

Accepted, December 2026.

## The question

A coding agent could use a brief before it starts. Which part of Blast Radius should it be able to reach, and how?

## Decision

Blast Radius speaks [A2A 1.0](https://a2a-protocol.org), the protocol for agents that ask other agents. A run is an A2A
task. The two have the same life, so nothing is stored twice:

| Run | Task |
|---|---|
| queued | submitted |
| running | working |
| waits for a decision | input required; the message says where a person can decide |
| approved | completed, with the brief as Markdown and as data |
| sent back as often as allowed | rejected |
| failed, cancelled | failed, cancelled |

"Input required" usually means that the agent which asked may answer. Here it may not. A decision that one program makes
about another program's work is not a review, and the audit log would be worth nothing. So a message to a waiting task is
refused, and the brief is not part of the task until somebody has approved it.

An agent sees only the tasks that agents have started, never what people have asked in the page.

`npm run blast ask <file>` plays the other agent. It knows nothing but the address: it reads the agent card, sends the
ticket, follows the task, and prints the brief as soon as somebody has approved it in the page.

## What was left out

Push notifications: they would mean a connection to an address that somebody else names. An agent follows the stream or
asks again.
