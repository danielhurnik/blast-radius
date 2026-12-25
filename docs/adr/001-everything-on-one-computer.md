# 1. Everything runs on one computer

Accepted, December 2026.

## Why

The owner wants a tool that depends on nobody: no account, no bill per call, nothing that can be switched off by
someone else. There is a second reason that holds for any company. The input is source code and internal tickets, and
many teams are not allowed to hand either to a third party.

## Decision

One command starts Neo4j, Ollama and the API as child processes and stops them again. State is in SQLite files. The
engine refuses every connection that would leave the computer ([threat model](../threat-model.md)).

## What this costs

- The models have to fit into 8 GB of graphics memory. A model of four billion parameters judges code clearly worse
  than a large hosted one. The design answers that with small, numbered pieces of evidence, answers that are forced into
  a schema, a check that is code, and a person who decides.
- One person, one computer, one run at a time.
- Nobody restarts it, backs it up or watches it.

## The same design on AWS

This is a design on paper. **It was never deployed, and no code in this repository calls AWS.** It is here because
"what would change?" is the obvious question, and because the answer shows where the local design bends.

| Part | Here | On AWS | What would change | The limit that matters |
|---|---|---|---|---|
| A run | a task inside the API process that goes on after the request has been answered | Lambda durable functions, one durable step per node of the agent | **The part to rewrite.** Nothing in a Lambda function goes on after the answer | 15 minutes per invocation, one year per execution |
| Waiting for a person | LangGraph's `interrupt()` and a checkpoint in SQLite | either a durable callback, or `DynamoDBSaver` and a new invocation for each decision | the callback replaces the checkpoint; keeping LangGraph's own is less work | `DynamoDBSaver` moves checkpoints from 350 KB on to S3 |
| Following a run | server-sent events that are read from SQLite and continue at `Last-Event-ID` | a REST API with response streaming, events in DynamoDB by run and number | Python cannot stream from Lambda's own runtime, so it needs the Lambda Web Adapter | a stream ends after 15 minutes, or after 5 without data; a sign of life every ten seconds and continuing at the last event already cover both |
| Indexing | seven steps in one process | Step Functions with a map over the files | steps hand each other the address of an object in S3 instead of the data | 256 KiB between two steps |
| Code graph | Neo4j Community as a child process | Neo4j Aura; the Cypher stays as it is | address and password come from Secrets Manager | connections: every function instance opens its own |
| Models | Ollama | Bedrock | `agent/llm.py` and `retrieval/embedder.py` | Titan Text Embeddings V2 has 1,024 dimensions and not 768, so everything is indexed again and the evals have to be repeated |
| Runs, events, audit | three SQLite files, one transaction for a decision and its audit row | DynamoDB with `TransactWriteItems` | everything in `storage/` | the hash chain needs one writer at a time, so its newest row has to be written with a condition |

Two things would not survive as they are. Tickets and code would leave the building, which is the point of this
decision. And the guard against other web pages would have to become a real login.

Sources, read on 25 December 2026:
[Lambda quotas](https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html),
[durable functions](https://aws.amazon.com/blogs/aws/build-multi-step-applications-and-ai-workflows-with-aws-lambda-durable-functions/),
[response streaming in Lambda](https://docs.aws.amazon.com/lambda/latest/dg/configuration-response-streaming.html) and in
[API Gateway](https://docs.aws.amazon.com/apigateway/latest/developerguide/response-transfer-mode.html),
[Step Functions quotas](https://docs.aws.amazon.com/step-functions/latest/dg/service-quotas.html),
[LangGraph checkpoints in DynamoDB](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/ddb-langgraph-checkpoint.html),
[Titan embeddings](https://docs.aws.amazon.com/bedrock/latest/userguide/titan-embedding-models.html).
