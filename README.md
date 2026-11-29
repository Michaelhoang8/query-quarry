# Query Quarry

A local database experiment workbench using **475,418 real City of Calgary building permits**. Write one restricted SQL query, run it on SQLite with and without selected secondary indexes and on DuckDB, inspect the actual plans, and compare complete typed results before comparing timings.

The rebuild adds disk-backed public data, a separate worker process, durable experiment history, verified write trials and process-kill recovery. The original synthetic SQLite exercise remains available through the documented legacy API.

The dark forest workbench uses locally bundled **Space Grotesk** for interface text and **JetBrains Mono** for SQL, plans and numerical evidence. Both fonts carry retained SIL Open Font License files; no font CDN is contacted.

![Actual community-history query and execution plans](docs/screenshots/indexed-query.jpg)

## Run locally

Python 3.12+ and roughly 1 GB of free working space are recommended. Source data is included; running the app needs no account, API key or network download after dependencies are installed.

    python -m venv .venv
    .venv/Scripts/python.exe -m pip install -r requirements.txt
    .venv/Scripts/python.exe scripts/seed_demo.py --workspace .runtime/demo
    .venv/Scripts/python.exe run.py --workspace .runtime/demo --port 8898

On Linux/macOS, use .venv/bin/python in place of .venv/Scripts/python.exe. Open **http://127.0.0.1:8898**. Preparation checks and loads the pinned CSV into both engines. The seed script executes six real experiments and refuses to overwrite an existing catalog; on later visits, run only the final command. To start an empty catalog, choose a new workspace path with run.py.

## Explore

- **Community history:** see a SQLite scan and temporary sort become a covering-index search. Change the right-hand engine to DuckDB to inspect its physical operator tree.
- **Annual totals / community distribution:** compare real aggregates and joins across engines. The comparator preserves nulls, exact integer values, duplicate multiplicity and column labels.
- **Integer division difference:** SQLite returns integer division for integer operands; DuckDB returns floating point. This is deliberately reported as a semantic difference.
- **Indexed write cost:** update 200 controlled rows on disposable copies. Every trial verifies rollback, committed values, unchanged row count and the exact aggregate delta. These are generated test updates, not actual permit corrections.
- **Experiments:** reopen saved requests, plans, samples and events. Load inputs to run a new experiment; editing SQL does not relabel an earlier result. JSON export contains the accepted request and source binding.

![Actual engine type difference](docs/screenshots/typed-difference.jpg)
![Verified disposable-copy write trials](docs/screenshots/write-cost.jpg)

Measurements include execute, fetch and typed row encoding. Copies, index construction, statistics and result hashing are excluded and identified separately. Read trials use one warmup; write trials use a fresh copy with a rollback probe that warms the affected pages. **The OS file cache is not cleared.** Results describe this machine, data, query and configuration; they are not a general database ranking or a hardware durability guarantee.

## Real source, explicit boundaries

The included [compressed CSV](data/calgary-permits.csv.gz) is a 9.25 MB projection of the City's [Building Permits dataset](https://data.calgary.ca/Business-and-Economic-Activity/Building-Permits/c2es-76ed), retrieved on 29 November 2026. It contains permits applied in 2000–2025 and excludes applicant names, addresses and coordinates. Current status reflects retrieval time, not historical status at application time.

Costs and area are exact scaled integers. Missing and negative published values remain visible: 36,366 missing costs and eight negative costs. No inflation or currency conversion is applied. Community labels are derived from observed source records, not an authoritative current geography register. The [source manifest](data/source.json) records the exact request, fields, response metadata and both hashes.

**Contains information licensed under the Open Government Licence – City of Calgary.** [Licence and attribution](https://data.calgary.ca/stories/s/Open-Calgary-Terms-of-Use/u45n-7awa). The City does not endorse this independent project.

## Correctness and recovery

    .venv/Scripts/python.exe -m unittest discover -s tests -v
    node --check app.js
    .venv/Scripts/python.exe scripts/verify_reference.py
    .venv/Scripts/python.exe scripts/validate_recovery.py --dataset .runtime/demo/dataset

The independent standard-library CSV oracle recomputes all 475,418 normalized rows and checks the five read cases across three engines plus 15 exact write-trial row hashes. Retained [experiment results](docs/validation/experiments.json), [independent reference](docs/validation/independent-reference.json) and [recovery drill](docs/validation/recovery.json) are inspectable without running the app.

The recovery drill kills an owned server during an actual query, observes its worker exit on parent-pipe closure, restarts the catalog, verifies the interrupted run has no partial result, then checks a successful query, 12 concurrent idempotent requests and running cancellation. This tests process failure, not power loss.

[Validation](docs/VALIDATION.md) · [Architecture and limits](docs/ARCHITECTURE.md) · [API](docs/API.md) · [Interview guide](docs/INTERVIEW.md) · [Data and dependencies](docs/PROVENANCE.md)

## Job reference

This rebuild is informed by Grafana Labs' [Senior Backend Engineer – Databases – Analytics, Canada remote](https://job-boards.greenhouse.io/grafanalabs/jobs/6209461004), first published 28 September 2026 and verified live with application fields on 29 November. The role's query execution, ingestion, storage and reliability responsibilities drive the project.

It is a **senior stretch reference**. This project uses Python to exercise embedded database engines; it does not claim Grafana employment, distributed production database experience, or the posting's Go/C++/Rust implementation experience. [Exact posting verification and mapping](docs/job-source.json).
