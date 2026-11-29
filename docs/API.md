# Local API

The service binds 127.0.0.1. Use the exact loopback Host and same Origin; cross-site requests fail. JSON requests require one bounded Content-Length, application/json and no transfer encoding. Duplicate keys and nonfinite numbers fail.

## Public-data experiments

GET /api/workspace returns source/prepared manifests, examples, schema, index definitions, limits and a workspace_id. Every POST below requires X-Quarry-Workspace with that exact value.

GET /api/experiments lists up to 500 experiments, newest first. GET /api/experiments/{id} returns the accepted request, lifecycle events and complete result artifact if one was published.

POST /api/experiments accepts exactly these common fields:

| Field | Contract |
| --- | --- |
| kind | read or write |
| name | 1–100 printable characters |
| request_key | 1–100 ASCII letters/digits or underscore, period, colon, hyphen |
| indexes | Unique subset of community_date, status_date, cost |
| runs | Integer 3–7; boolean is not an integer |

A read additionally requires sql and parameters. A write instead requires batch_size (integer 1–1,000). Read SQL is limited to 8,192 characters, 500 syntax nodes and 35 nesting levels. Use exactly the named $parameters present in SQL; values are null, finite numbers, exact JavaScript integers or strings up to 200 characters. Only permits, communities and their nonrecursive CTEs are readable. The SQL profile is intentionally smaller than either engine dialect.

An accepted request returns 202 with id and replayed:false. An exact same-key retry returns 200 and the original id, even if the run was interrupted. Reusing a key with different inputs returns 409. Queue/history capacity returns 429. Invalid inputs return 400. Wrong workspace identity returns 409.

POST /api/experiments/{id}/cancel requires an empty JSON object. It atomically fences publication before the manager stops any active worker. Cancelling an already terminal job is a no-op. Missing IDs return 404.

Lifecycle: queued → running → completed or failed; queued/running may become cancelled. A process restart changes formerly running jobs to interrupted. Completed means the worker published a complete experiment artifact, **not that every engine query succeeded or all results matched**. Inspect each variant's error and comparison verdict.

Result previews contain at most 100 rows; full typed results are bounded at 20,000 rows/4 MiB. Hashes describe the bounded complete result only when complete is true. A capped/failed/unstable comparison is inconclusive. Downloaded JSON is the same object returned by the detail route, with no database paths or source-file download route.

## Compatibility routes

GET /api/catalog and POST /api/compare preserve the original synthetic customers/orders SQLite exercise. Its body is sql, parameters and indexes; its bounded-preview semantics and index names belong to that legacy API. It is not used by the new interface or included in public-data evidence.
