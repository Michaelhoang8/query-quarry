# Architecture

## Data preparation

One pinned, projected Calgary CSV response is retained as gzip. Both compressed and uncompressed hashes are checked before import. The importer requires the expected columns, unique ordered permit identifiers, bounded printable fields, midnight source civil dates and exact scaled integers. Scaling operates on the decimal coefficient and exponent rather than context-rounded arithmetic: even a very long nonzero fractional-cent tail is rejected.

The importer builds SQLite and DuckDB in a private staging directory. Both engines stream their full ordered rows back through the canonical digest; a mismatch fails preparation. The complete directory is then renamed into place. A prepared manifest must include exactly both database hashes, the pinned source hash, row count and canonical hash. Every worker verifies those files before copying them. This assumes trusted local files without concurrent external modification; it is not a defense against hostile filesystem replacement.

The row_id is the deterministic import ordinal; permit_id is the publisher identifier. Baseline SQLite has primary-key indexes, with automatic indexes disabled. The selected-index variant adds only chosen, fixed DDL definitions. DuckDB uses its column store and native planner; these are not equivalent physical index designs.

## Experiment lifecycle

The catalog is a separate SQLite database using WAL, foreign keys, FULL synchronous mode and short BEGIN IMMEDIATE mutations. Accepted request JSON and source hash form a SHA-256 fingerprint. The request key and receipt are stored in the same transaction. A same-key retry returns the original ID; changed inputs conflict. Eight active jobs and 500 total retained experiments bound catalog growth.

One manager claims a queued row transactionally and starts an owned Python child process. No benchmark runs in an HTTP thread. Each child receives its request and dataset path, reads from disposable copies, and publishes a complete JSON artifact by file replacement. The parent publishes that artifact in a catalog transaction only while the job is still running.

Cancellation changes catalog state first. A result arriving after cancellation cannot overwrite it. The manager kills and waits for the owned child handle. Shutdown interrupts active work; queued jobs remain queued. On startup, previous running rows become interrupted; benchmark timings are never silently resumed or combined across processes.

A dedicated child thread watches the parent's stdin pipe with unbuffered os.read. Parent death closes the pipe and exits the child. This avoids an orphan benchmark consuming resources after a server crash. An observational phase file identifies the actual query boundary for the kill drill; there is no HTTP fault-injection endpoint. Crash leftovers are retained in the ignored workspace for inspection; after all app processes stop, remove an unwanted workspace explicitly to reclaim them.

## Read contract

The exact same SQL text and named $parameters go to each engine. SQLGlot parses one bounded SELECT/set expression with an allowlist of relational nodes, table names, functions and types. There is no automatic dialect transpilation hiding differences. Unsupported syntax is rejected or produces an explicit engine error.

SQLite additionally uses query_only, its authorizer, expression/column/length/attachment limits and a progress handler. DuckDB rechecks statement type, disables external access and extension loading, locks configuration, uses one thread, a 128 MB internal memory limit and no temp spilling. These settings are defense in depth for a **local trusted-user tool**, not an OS sandbox. The DuckDB limit does not cap total Python/process memory, result buffers or OS caches.

A browser read is bounded by a two-second per-query interrupt, a SQLite VM-step ceiling and the worker's 90-second wall deadline. Interrupt timers are cancelled and joined before the next query can begin. Results stop after 20,000 rows or 4 MiB of typed row encoding. A clipped result is **inconclusive**, even when previews match.

Values are tagged as null, integer, float, decimal, boolean or text. Integers are decimal strings in exported cells, preserving values beyond JavaScript's safe integer range. Full bounded row multisets include duplicate multiplicity; column names are case-sensitive. Ordered equality refers to observed final result order, not a promise without ORDER BY. Repeated-run stability checks full typed multisets. No rounding/tolerance hides numeric differences.

## Measurement contract

Read timing covers execute, fetch and row encoding; plan generation and hash/sort comparison are excluded. Each variant uses a fresh copied database and a single connection, one warmup and 3–7 measured repetitions. Variant order rotates with catalog sequence. Raw samples, median/min/max, versions, setup costs, configuration and host information are retained. SQLite statement caching and automatic indexes are disabled; ANALYZE runs before measurements.

Writes are a separate fixed workload: first N non-null cost rows, ordered by row ID, each incremented by one scaled cent. Every trial starts from a copied database, performs and verifies a rollback, then times BEGIN + parameterized updates + COMMIT and checks exact resulting values and totals. Original source databases never change. These updates are controlled fixtures, not real source corrections.

OS file caches are not cleared. Copying, verification and prior workloads affect cache state; the rollback probe warms write pages. Engines implement durability differently. Allocated SQLite page deltas are not precise live memory usage. Three to seven local samples are useful for inspecting this query, not proof of a universal speed advantage or production capacity.

## HTTP and UI

The server binds loopback only and checks exact Host/Origin, rejects cross-site requests, duplicate JSON fields, nonfinite JSON and malformed lengths, and requires the current workspace ID for new mutations. CSP restricts resources to this app. There is no authentication, multi-user authorization or internet deployment claim.

Browser selection requests are generation-fenced. A saved result keeps its accepted inputs and source identity even while the editor changes. Unknown submission outcomes retain the exact body/key for a same-request retry in session storage. A new explicit run gets a new request key. Plans and source values are rendered as text, not HTML.

The old /api/catalog and /api/compare routes retain the original synthetic SQLite exercise for compatibility; the rebuilt interface uses /api/workspace and durable /api/experiments. Legacy results are not mixed into the public-data catalog.

The local evidence seeder can explicitly set a finite 2–10 second per-query budget; CI uses 10 to tolerate shared-runner scheduling. It passes the value to the single-job worker CLI and the report records it. This does not change the browser default or the worker wall-clock/VM-step bounds.
