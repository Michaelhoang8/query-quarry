"""Documented query starting points; all values remain editable."""

from .dataset import COLUMNS, INDEXES, source_manifest

EXAMPLES = [
    {
        "id": "community",
        "name": "Community history",
        "kind": "read",
        "indexes": ["community_date"],
        "sql": "SELECT permit_id, applied_date, cost_cents\nFROM permits\nWHERE community_code = $community\n  AND applied_date >= $since\nORDER BY applied_date, permit_id\nLIMIT 25",
        "parameters": {"community": "BLN", "since": "2020-01-01"},
    },
    {
        "id": "annual",
        "name": "Annual permit totals",
        "kind": "read",
        "indexes": [],
        "sql": "SELECT SUBSTR(applied_date, 1, 4) AS year,\n       COUNT(*) AS permits,\n       SUM(cost_cents) AS reported_cost_cents,\n       SUM(housing_units) AS housing_units,\n       COUNT(cost_cents) AS known_costs\nFROM permits\nGROUP BY SUBSTR(applied_date, 1, 4)\nORDER BY year",
        "parameters": {},
    },
    {
        "id": "join",
        "name": "Community cost distribution",
        "kind": "read",
        "indexes": ["community_date"],
        "sql": "SELECT c.code, c.display_name, COUNT(*) AS permits,\n       SUM(p.cost_cents) AS cost_cents\nFROM communities AS c\nJOIN permits AS p ON p.community_code = c.code\nWHERE p.applied_date >= $since\nGROUP BY c.code, c.display_name\nORDER BY permits DESC, c.code\nLIMIT 30",
        "parameters": {"since": "2023-01-01"},
    },
    {
        "id": "division",
        "name": "Integer division difference",
        "kind": "read",
        "indexes": [],
        "sql": "SELECT permit_id, cost_cents / 100 AS reported_cost\nFROM permits\nWHERE cost_cents IS NOT NULL\nORDER BY row_id\nLIMIT 5",
        "parameters": {},
    },
    {
        "id": "nulls",
        "name": "Missing and negative source costs",
        "kind": "read",
        "indexes": ["cost"],
        "sql": "SELECT\n  SUM(CASE WHEN cost_cents IS NULL THEN 1 ELSE 0 END) AS missing,\n  SUM(CASE WHEN cost_cents < 0 THEN 1 ELSE 0 END) AS negative,\n  MIN(cost_cents) AS smallest,\n  MAX(cost_cents) AS largest\nFROM permits",
        "parameters": {},
    },
    {
        "id": "write",
        "name": "Indexed write cost",
        "kind": "write",
        "indexes": ["cost", "community_date"],
        "batch_size": 200,
    },
]


def catalog(manifest, workspace_id):
    return {
        "workspace_id": workspace_id,
        "dataset": manifest,
        "source": source_manifest(),
        "examples": EXAMPLES,
        "columns": COLUMNS,
        "indexes": INDEXES,
        "limits": {
            "queue": 8,
            "history": 500,
            "worker_seconds": 90,
            "query_seconds": 2,
            "result_rows": 20000,
            "result_bytes": 4194304,
            "preview_rows": 100,
        },
        "variants": {
            "sqlite_scan": "SQLite / primary keys only",
            "sqlite_indexed": "SQLite / selected indexes",
            "duckdb": "DuckDB / column store",
        },
    }
