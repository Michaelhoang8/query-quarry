# Validation

## Retained local execution

On 29 November 2026, the final local suite passed **35 Python tests**, JavaScript syntax checking and Ruff checks for the new Python implementation. Tests include actual SQLite/DuckDB execution, deliberate semantic differences, null/type/multiplicity handling, capped-result inconclusiveness, read restrictions, actual query interruption followed by a successful query, copied write rollback and exact commit verification, concurrent receipt/claim operations, cancellation publication fencing and real HTTP parsing/origin/workspace boundaries.

The evidence tests independently read all 475,418 original CSV rows. They reject nine report mutations: missing case, missing implementation hashes, wrong canonical digest, wrong parameter, wrong result digest, changed displayed value, wrong write delta, false semantic verdict and missing timing sample. Prepared manifests with omitted/wrong file-hash names also fail. A document check verifies explicit/wrapping editor labels and unique IDs; it is not a complete accessibility certification.

The final report was regenerated from a **fresh post-fix import** and six real experiments with five measured repetitions each: 18 variant runs and 90 timing samples. [Experiments](validation/experiments.json) bind implementation files, exact requests, publisher/canonical hashes, engine configuration and host metadata. Timings are observations, not performance acceptance thresholds.

## Independent reference

[verify_reference.py](../scripts/verify_reference.py) uses the standard library without importing either engine or the importer. It recomputes the full canonical row digest directly from the pinned CSV, then independently calculates community history, annual aggregation, community join, missing/negative costs and integer division. All five read cases across three engines and 15 write-trial row hashes pass: [independent-reference.json](validation/independent-reference.json).

The verifier requires the complete case/variant set, current implementation hashes, prescribed SQL/parameters/indexes, accepted request fingerprints, complete results, row count/column names, full ordered and multiset hashes, exact visible previews and expected comparison verdicts. It rejects omissions instead of accepting a matching subset.

## Actual process failure

[validate_recovery.py](../scripts/validate_recovery.py) starts owned temporary loopback servers and copied workspaces. It kills its server during a real SQLite query phase and observes the child exit after parent stdin closes. The persisted row is running before restart and interrupted afterward, with no partial artifact. Retrying the original key returns that same interrupted job.

Twelve concurrent HTTP submissions after restart produce one new job and 11 idempotent replays. That query completes with equal results across all engines. A separate running query is cancelled; the child exits and no late result publishes. Source database hashes remain unchanged. [recovery.json](validation/recovery.json) retains these observations.

Observed child exit time is polling-based evidence from this machine, not a latency SLA. The drill covers process termination, not power loss, disk-full behavior, filesystem corruption or hardware fsync guarantees. Crash leftovers belong to the disposable workspace; no user or cloud services are stopped.

## Browser evidence

The root reviewer used CUA to operate the live app. Seven [capture records](validation/screenshots.json) identify actual saved JPEG bytes, dimensions and filesystem save timestamps:

- [Indexed query](screenshots/indexed-query.jpg): loaded retained Community index review experiment #7, restored its accepted inputs and inspected 25 equal typed rows across three variants.
- [Column-store plan](screenshots/column-store.jpg): selected actual DuckDB physical operators.
- [Measured samples](screenshots/measurements.jpg): inspected five repetitions and index setup cost.
- [Typed differences](screenshots/typed-difference.jpg): inspected paired integer/float rows, counts and collapsed raw details.
- [Copied writes](screenshots/write-cost.jpg): inspected five rollback/commit-verified trials and loaded accepted inputs.
- [Source/schema](screenshots/source.jpg): inspected publisher provenance, fields and preserved exceptions.
- [Mobile](screenshots/mobile.jpg): requested a 390×844 viewport, measured a 375 px document width and confirmed no page-level horizontal overflow.

The earlier functional review submitted experiment #7. The final dark-theme recapture loaded that saved experiment; it did not run a new timing trial or download. Space Grotesk and the local fonts loaded, and no error or warning logs were observed. The dark-only revision was qualified in `.runtime/dark-evidence-final`; the later CI-budget change was independently rerun in `.runtime/ci-budget-final` and now supplies the retained six-case report. [Theme validation](validation/dark-theme.json).

The earlier browser review downloaded [browser-export.json](validation/browser-export.json); its parsed object matched the saved live catalog object exactly. The browser experiment is separate from the freshly regenerated six-case report, so observed timings differ.

No browser console errors were observed in reviewed flows. This is recorded functional/visual review, not exhaustive browser coverage or assistive-technology certification.

## Reproduce

Use the README commands for unit/HTTP tests and retained reference verification. To regenerate the six-case report without changing an existing workspace:

    python scripts/seed_demo.py --workspace .runtime/fresh-review --output .runtime/review-experiments.json
    python scripts/verify_reference.py --report .runtime/review-experiments.json --output .runtime/review-reference.json
    python scripts/validate_recovery.py --dataset .runtime/fresh-review/dataset --output .runtime/review-recovery.json

CI configures Python 3.12 and 3.13 on Ubuntu 24.04 and Windows. It installs pinned engines, runs tests, executes all six fresh examples, verifies them independently and runs the actual process-kill drill. CI status is determined by the published workflow, not inferred from local execution.

## Independent source review

A separate read-only reviewer ran the then-current 29-test core/HTTP suite and reconciled all 90 timing samples against 18 median/min/max summaries. They found a Decimal context-rounding edge: a long fractional tail could vanish before exact scaling validation. The importer now uses integer coefficient/exponent arithmetic, and that case and extreme exponents are regression-tested. Four evidence/document tests were added afterward. [Review record](validation/independent-review.json).

## CI scheduling budget

A Windows Python 3.13 run interrupted the annual SQLite selected-index query on its second measured repetition at the normal two-second wall deadline. Its preceding sample was 216.4 ms; the unchanged primary-key copy completed five samples at 215–223 ms. No result mismatch was observed. A shared runner can pause a process long enough to exhaust a wall-clock safety budget; the failure was retained rather than retried silently.

The evidence CLI now accepts an explicit finite `--query-seconds` value from 2 through 10. CI uses 10 seconds, passes it to the owned worker, and records it in each read experiment. The browser service still defaults to 2 seconds. The 90-second whole-worker and SQLite VM-step limits remain active. Tests reject nonfinite/out-of-range budgets and execute all three real engines through the worker CLI against a small fixture to check propagation. No timing ranking or speed threshold is asserted. A failed seed run writes its full report to `failed-experiment.json` while keeping the CI error concise. [Budget evidence](validation/ci-budget.json).
