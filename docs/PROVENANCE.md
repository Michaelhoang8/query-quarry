# Sources and licences

## Calgary permits

[City of Calgary Building Permits](https://data.calgary.ca/Business-and-Economic-Activity/Building-Permits/c2es-76ed), dataset c2es-76ed. The [source manifest](../data/source.json) contains the exact single-response Socrata projection/filter/order, 13 retained fields, retrieval timestamp, ETag, Last-Modified, 475,418 rows, 93,655,935 uncompressed bytes and both SHA-256 hashes. The snapshot was retrieved on 29 November 2026; publication statuses may change upstream.

The retained application-date interval is 2000 inclusive through 2025 inclusive. There are no applicant names, addresses or coordinates. Costs are the publisher's estimates, not actual expenditure. Negative and missing values remain as published. No independently verified business interpretation is assigned to negative entries. Derived community labels use observed source frequency, with lexical tie-breaking.

**Contains information licensed under the Open Government Licence – City of Calgary.**

[Official licence, version 2.1](https://data.calgary.ca/stories/s/Open-Calgary-Terms-of-Use/u45n-7awa). It permits lawful reuse with attribution and includes exclusions and warranty limits. The City of Calgary does not endorse this independent project. Its logo is not used. The gzip is redistributed under that source licence, not the repository's software MIT licence.

The downloader refuses to replace a pinned snapshot. Refreshing data should create a separately reviewed dataset/workspace and regenerated evidence, not quietly change existing experiments.

## Engines and parser

- [DuckDB](https://duckdb.org/docs/2.0/clients/python/overview), Python package 2.0.1, MIT. The app executes actual embedded DuckDB, not a mocked query planner.
- [SQLGlot](https://github.com/tobymao/sqlglot), Python package 30.35.0, MIT. Used to enforce the documented restricted AST profile; SQL text is not transpiled.
- [SQLite](https://www.sqlite.org/copyright.html), bundled with Python, public domain. Actual runtime version is retained per experiment.
- Python standard library and browser APIs provide the server, catalog, source parsing and interface. No runtime CDN, remote font, model API or paid service is required.

Dependency versions are pinned in requirements.txt. Runtime evidence records the engine and Python versions actually used. Python's bundled SQLite version varies across platforms; CI validates semantic behavior on Windows and Linux rather than expecting identical plan text or timings.

DuckDB's [security overview](https://duckdb.org/docs/2.0/operations_manual/securing_duckdb/overview) explains why SQL execution is not intrinsically an OS sandbox. The [configuration reference](https://duckdb.org/docs/2.0/configuration/overview) and [extension security](https://duckdb.org/docs/2.0/operations_manual/securing_duckdb/securing_extensions) inform the local execution restrictions.

## Original fixtures and visuals

The small FIX-* unit-test rows, legacy customers/orders and +1-cent write adjustments are controlled original fixtures, clearly separate from the real Calgary snapshot. They are not actual transactions or publisher corrections.

The page in `pages/` also uses [APSW](https://rogerbinns.github.io/apsw/) to watch SQLite read its file. It's only needed to record again.

## Fonts

Anybody and Rethink Sans, both under the SIL Open Font License. The licence files are beside the fonts.
