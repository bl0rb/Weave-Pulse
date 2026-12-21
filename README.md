# Weave Pulse

**Quality monitoring and regression testing for Weave and other AI assistants, built around OpenTelemetry and structured events.**

> **Status** · Architecture proposal. This repository contains the design and interface specifications. There is no runnable release yet.

## Did the last change make answers better?

A new reranker cuts response time by half. Customers still give the same ratings. But for questions about cancellations, the assistant now cites an outdated policy. How would you catch that before the next release?

Weave Pulse is designed to connect three kinds of evidence. A trace shows how a request ran. A quality event records which document versions the assistant used and cited. A benchmark replays the same questions against a baseline so reviewers can see exactly which answers changed.

## What Pulse will measure

| Question | Evidence |
| --- | --- |
| Where did the assistant spend time? | Distributed traces, time to first token and response latency |
| Did search find the expected document? | Ranked results, document versions, Recall@k, Hit@1 and MRR |
| Does the cited passage support the claim? | Claim-level checks against passages explicitly approved for review |
| What changed after a release? | Paired test results by question, knowledge collection and metadata |
| Where do users need better answers? | Missing context, clarification requests, feedback and rating coverage |

A citation tells us that the assistant pointed to a source. Checking whether that source supports the answer requires access to the relevant passage. Checking whether the policy itself is correct may still require a human reviewer.

## How it fits together

~~~mermaid
flowchart LR
    W[Weave or another AI assistant] -->|OTLP| C[OpenTelemetry Collector]
    C -->|Traces and metrics| T[Existing monitoring]
    C -->|Optional OTLP logs| P[Pulse]
    W -->|Durable HTTPS events| P
    P --> D[(PostgreSQL)]
    P --> R[Reports and CI results]
    P -->|Isolated benchmark requests| W
~~~

Pulse runs outside the live chat path. Weave can continue answering questions while Pulse is offline. The proposed integration supports two alternative routes for quality events.

- **OTLP logs** suit trend analysis when occasional gaps are acceptable.
- **HTTPS with a local outbox** supports retries and deduplication. Pulse acknowledges each event after durable storage.

Technical traces can be sampled independently. Benchmark traffic stays out of production quality reports.

## Data boundaries

The default design keeps prompts, answers and source passages out of telemetry. Operators can enable selected content fields for approved collections. Pulse must enforce collection access before aggregation and detail views, apply retention rules and process deletion requests.

When content is unavailable, Pulse can still report citation coverage. It marks semantic checks as unavailable.

## Design documents

The specifications are currently in German.

- [Weave integration](01-Weave.md) covers instrumentation, answer IDs, event schemas, export profiles and delivery.
- [Pulse architecture](02-Middleware.md) covers ingestion, access control, storage, evaluation, benchmarks and reporting APIs.

## First milestone

Ingest one answer event, replay it without double-counting, attach feedback and compare two benchmark runs. The first end-to-end test should flag a changed source for a single question even when the overall score stays the same.
