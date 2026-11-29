# Interview guide

## A 45–60 second explanation

“I rebuilt a query-plan lab around about 475,000 real Calgary building permits. You can run the same query on SQLite with and without selected indexes and on DuckDB, inspect the actual plans, and compare the results before looking at timing. I wanted to avoid a benchmark that looked convincing while answering a different question, so I compare typed values, duplicate counts and column names. One example intentionally exposes integer division differences.

“The backend keeps durable experiment receipts and runs each job in an owned process. Cancellation prevents a late result from publishing. I killed the server during a real query, checked the child stopped, and verified the run recovered as interrupted rather than presenting partial timing. I also wrote a separate CSV calculation that checks the full normalized dataset and the retained results.”

Use this wording only after personally reviewing and running the parts you intend to discuss. It describes the repository's implementation and retained automated evidence, not a claim of production employment or manual data collection.

## Follow-up questions

**Where did the data come from?** A single projected CSV response from the City of Calgary's public Socrata dataset. The compressed bytes are in the repository, with the exact request and hashes in [data/source.json](../data/source.json). No website scraping, invented permits or paid API were used. Status is as retrieved, not status at application time.

**Why exact scaled integers?** Floating-point conversion can hide differences in currency-like values. Costs are stored as hundredths of the source field and area as hundredths of square feet. Nulls and negative values remain intact. Review uncovered that ordinary Decimal multiplication could round a long fractional tail before validation; coefficient/exponent arithmetic now rejects that case exactly.

**Why compare values before speed?** The same SQL can have different semantics across engines. Integer division returns an integer in one example and a float in the other. The UI shows typed side-by-side differences. A matching first page does not establish full equality, so capped results are inconclusive.

**What changed the SQLite plan?** The community/date/permit/cost index covers the selected fields and ordering. The actual plan switches from scanning and sorting to a covering-index search for that query. Baseline SQLite still has primary-key indexes. Index setup time and allocated pages are reported separately.

**What does the timing prove?** Only the measured workload under the retained local conditions. There are warmups, repeated samples, versions and configuration, but no cold-cache guarantee, production traffic or universal engine ranking. Write trials include BEGIN/update/COMMIT after a rollback probe warms affected pages.

**What happens if I click Run twice?** Each intentional run creates a new request key. A retry after an uncertain response reuses the exact body/key and retrieves the same experiment. Concurrent same-key submissions produce one receipt. A different body with that key conflicts.

**How does cancellation avoid a race?** Catalog state changes first. Result publication checks that the row is still running within its transaction. The manager kills its owned child, and a late artifact cannot change cancelled to completed. Parent-pipe EOF also stops a child after server death.

**Does it protect an internet-facing SQL service?** No. It is a local trusted-user workbench with explicit table/AST/function checks, engine restrictions, result caps and process deadlines. It does not implement authentication, hostile multi-tenant isolation or a total process-memory cap.

**Why have an independent oracle?** Agreement between engines can share an importer defect. The separate standard-library script reads the original CSV and independently calculates the normalized row digest and reference queries. Mutation tests require corrupted evidence to fail.

## A useful demonstration

1. Run the README setup, load Community history, and explain the actual scan/search plans.
2. Select DuckDB on the right and inspect a physical operator's details.
3. Open Integer division difference, then Typed differences; explain values versus types and ordered result equality.
4. Open Indexed write cost; distinguish generated updates on copies from real Calgary permit data.
5. Show the accepted inputs, run events and JSON export, then explain the retained process-kill report.

[Architecture](ARCHITECTURE.md), [validation](VALIDATION.md), [independent verifier](../scripts/verify_reference.py) and [recovery harness](../scripts/validate_recovery.py) contain the implementation details.

## Role fit

The reference is Grafana Labs' [senior database/analytics backend posting](https://job-boards.greenhouse.io/grafanalabs/jobs/6209461004), verified 29 November 2026. It motivates query execution, ingestion and reliability work. This Python/embedded-engine project is adjacent evidence; it does not claim the role's Go/C++/Rust stack, distributed production database experience or employer affiliation.
