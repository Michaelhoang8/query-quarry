"""Independent standard-library CSV oracle; does not import either engine or importer."""

import argparse
import csv
import gzip
import hashlib
import json
import math
from collections import Counter, defaultdict
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VARIANTS = {"sqlite_scan", "sqlite_indexed", "duckdb"}
QUERIES = {
    "community": "SELECT permit_id, applied_date, cost_cents FROM permits WHERE community_code = $community AND applied_date >= $since ORDER BY applied_date, permit_id LIMIT 25",
    "annual": "SELECT SUBSTR(applied_date, 1, 4) AS year, COUNT(*) AS permits, SUM(cost_cents) AS reported_cost_cents, SUM(housing_units) AS housing_units, COUNT(cost_cents) AS known_costs FROM permits GROUP BY SUBSTR(applied_date, 1, 4) ORDER BY year",
    "join": "SELECT c.code, c.display_name, COUNT(*) AS permits, SUM(p.cost_cents) AS cost_cents FROM communities AS c JOIN permits AS p ON p.community_code = c.code WHERE p.applied_date >= $since GROUP BY c.code, c.display_name ORDER BY permits DESC, c.code LIMIT 30",
    "division": "SELECT permit_id, cost_cents / 100 AS reported_cost FROM permits WHERE cost_cents IS NOT NULL ORDER BY row_id LIMIT 5",
    "nulls": "SELECT SUM(CASE WHEN cost_cents IS NULL THEN 1 ELSE 0 END) AS missing, SUM(CASE WHEN cost_cents < 0 THEN 1 ELSE 0 END) AS negative, MIN(cost_cents) AS smallest, MAX(cost_cents) AS largest FROM permits",
}
PARAMETERS = {
    "community": {"community": "BLN", "since": "2020-01-01"},
    "join": {"since": "2023-01-01"},
}
INDEXES = {
    "community": ["community_date"],
    "join": ["community_date"],
    "nulls": ["cost"],
    "write": ["community_date", "cost"],
}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def encoding(rows):
    encoded = []
    for row in rows:
        cells = []
        for value in row:
            if value is None:
                cells.append(["null"])
            elif type(value) is int:
                cells.append(["integer", str(value)])
            elif type(value) is float:
                cells.append(["float", repr(value)])
            else:
                cells.append(["text", value])
        encoded.append(json.dumps(cells, ensure_ascii=False, separators=(",", ":")))
    return encoded


def digest(rows, ordered=True):
    values = encoding(rows)
    return hashlib.sha256(
        ("\n".join(values if ordered else sorted(values)) + "\n").encode()
    ).hexdigest()


def reference():
    source = json.loads((ROOT / "data/source.json").read_text(encoding="utf-8"))
    path = ROOT / "data/calgary-permits.csv.gz"
    require(
        hashlib.sha256(path.read_bytes()).hexdigest() == source["gzip_sha256"],
        "Compressed source hash differs",
    )
    raw_digest = hashlib.sha256()
    with gzip.open(path, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            raw_digest.update(chunk)
    require(raw_digest.hexdigest() == source["raw_sha256"], "Raw source hash differs")
    annual = defaultdict(lambda: [0, 0, 0, 0])
    join = defaultdict(lambda: [0, 0])
    names = defaultdict(Counter)
    community, division, writes = [], [], []
    missing = negative = 0
    low = high = None
    canonical = hashlib.sha256()
    count = 0
    with gzip.open(path, "rt", encoding="utf-8-sig", newline="") as stream:
        for count, row in enumerate(csv.DictReader(stream), 1):
            cost = (
                int(Decimal(row["estprojectcost"]) * 100)
                if row["estprojectcost"]
                else None
            )
            area = int(Decimal(row["totalsqft"]) * 100) if row["totalsqft"] else None
            units = int(Decimal(row["housingunits"]))
            applied = row["applieddate"][:10]
            normalized = [
                count,
                row["permitnum"],
                row["statuscurrent"] or None,
                applied,
                row["issueddate"][:10] or None,
                row["completeddate"][:10] or None,
                row["permittype"] or None,
                row["permitclassgroup"] or None,
                row["workclassgroup"] or None,
                row["communitycode"] or None,
                row["communityname"] or None,
                units,
                cost,
                area,
            ]
            canonical.update(
                (
                    json.dumps(normalized, ensure_ascii=False, separators=(",", ":"))
                    + "\n"
                ).encode()
            )
            group = annual[applied[:4]]
            group[0] += 1
            group[1] += cost or 0
            group[2] += units
            group[3] += cost is not None
            names[row["communitycode"]][row["communityname"] or None] += 1
            if applied >= "2023-01-01":
                join[row["communitycode"]][0] += 1
                join[row["communitycode"]][1] += cost or 0
            if row["communitycode"] == "BLN" and applied >= "2020-01-01":
                community.append((row["permitnum"], applied, cost))
            if cost is None:
                missing += 1
            else:
                negative += cost < 0
                low = cost if low is None else min(low, cost)
                high = cost if high is None else max(high, cost)
                if len(division) < 5:
                    division.append((row["permitnum"], cost))
                if len(writes) < 200:
                    writes.append((count, cost + 1))
    labels = {
        code: sorted(counts, key=lambda label: (-counts[label], label or ""))[0]
        for code, counts in names.items()
    }
    expected = {
        "community": (
            ["permit_id", "applied_date", "cost_cents"],
            sorted(community, key=lambda row: (row[1], row[0]))[:25],
        ),
        "annual": (
            ["year", "permits", "reported_cost_cents", "housing_units", "known_costs"],
            [(year, *values) for year, values in sorted(annual.items())],
        ),
        "join": (
            ["code", "display_name", "permits", "cost_cents"],
            sorted(
                [(code, labels[code], *values) for code, values in join.items()],
                key=lambda row: (-row[2], row[0]),
            )[:30],
        ),
        "nulls": (
            ["missing", "negative", "smallest", "largest"],
            [(missing, negative, low, high)],
        ),
    }
    return source, canonical.hexdigest(), count, expected, division, writes


def validate(payload, oracle):
    source, canonical, count, expected, division, writes = oracle
    require(payload.get("format") == "quarry-experiments-v2", "Unknown report format")
    files = sorted(
        [*ROOT.glob("quarry/*.py"), ROOT / "run.py", ROOT / "scripts/seed_demo.py"]
    )
    hashes = {
        str(file.relative_to(ROOT)).replace("\\", "/"): hashlib.sha256(
            file.read_bytes()
        ).hexdigest()
        for file in files
    }
    require(
        payload.get("implementation_sha256") == hashes,
        "Implementation hashes differ or are incomplete",
    )
    require(
        payload["dataset"]["source_sha256"] == source["raw_sha256"],
        "Dataset source mismatch",
    )
    require(
        payload["dataset"]["canonical_sha256"] == canonical
        and payload["dataset"]["rows"] == count == source["rows"],
        "Independent full-row digest/count mismatch",
    )
    cases = payload["experiments"]
    require(
        len(cases) == 6
        and {case["example"] for case in cases} == {*expected, "division", "write"},
        "Missing or duplicate experiment case",
    )
    checks = 0
    for case in cases:
        name, result, request = case["example"], case["result"], case["request"]
        require(
            case["status"] == "completed" and case["error"] is None,
            "Experiment not completed",
        )
        require(
            case["source_hash"] == source["raw_sha256"], "Accepted source hash differs"
        )
        fingerprint = hashlib.sha256(
            (
                source["raw_sha256"]
                + "\n"
                + json.dumps(
                    request, sort_keys=True, ensure_ascii=False, separators=(",", ":")
                )
            ).encode()
        ).hexdigest()
        require(
            case["fingerprint"] == fingerprint
            and request["request_key"] == "demo-" + name,
            "Accepted request fingerprint differs",
        )
        require(
            request["indexes"] == INDEXES.get(name, []),
            "Index design differs from the prescribed case",
        )
        if name != "write":
            require(
                " ".join(request["sql"].split()) == QUERIES[name]
                and request["parameters"] == PARAMETERS.get(name, {}),
                "Query or bound values differ from the reference case",
            )
        require(
            result["source"]
            == {
                "sha256": source["raw_sha256"],
                "canonical_sha256": canonical,
                "rows": count,
            },
            "Result source binding differs",
        )
        require(set(result["variants"]) == VARIANTS, "Missing engine variant")
        require(
            request["runs"] == 5 and result["measurement"]["measured_runs"] == 5,
            "Evidence requires five repetitions",
        )
        require(
            set(result["measurement"]["order"]) == VARIANTS
            and len(result["measurement"]["order"]) == 3,
            "Invalid variant order",
        )
        for variant, report in result["variants"].items():
            require(
                report["error"] is None and len(report["samples"]) == 5,
                "Failed or incomplete engine run",
            )
            require(
                all(
                    type(sample["milliseconds"]) in (int, float)
                    and math.isfinite(sample["milliseconds"])
                    and sample["milliseconds"] >= 0
                    for sample in report["samples"]
                ),
                "Invalid timing",
            )
            if name == "write":
                require(
                    request["kind"] == "write" and request["batch_size"] == 200,
                    "Wrong write contract",
                )
                require(len(report["trials"]) == 5, "Missing write trial")
                expected_hash = hashlib.sha256(
                    "\n".join(encoding(writes)).encode()
                ).hexdigest()
                for trial in report["trials"]:
                    require(
                        trial["updated_rows"] == 200
                        and trial["cost_delta_cents"] == 200
                        and trial["rollback_verified"] is True
                        and trial["commit_verified"] is True
                        and trial["changed_rows_sha256"] == expected_hash,
                        "Write verification differs from independent expected rows",
                    )
                    checks += 1
                continue
            require(request["kind"] == "read", "Wrong read contract")
            columns, rows = (
                expected[name]
                if name != "division"
                else (
                    ["permit_id", "reported_cost"],
                    [
                        (
                            permit,
                            float(cost / 100)
                            if variant == "duckdb"
                            else (abs(cost) // 100) * (-1 if cost < 0 else 1),
                        )
                        for permit, cost in division
                    ],
                )
            )
            observed = report["result"]
            require(
                observed["complete"] is True and report["stable"] is True,
                "Bounded or unstable result",
            )
            require(
                observed["columns"] == columns and observed["row_count"] == len(rows),
                "Column labels or cardinality differ",
            )
            require(
                observed["ordered_sha256"] == digest(rows)
                and observed["multiset_sha256"] == digest(rows, False),
                "Independent row values differ",
            )
            preview = [
                [
                    {"type": cell[0], "value": cell[1] if len(cell) > 1 else None}
                    for cell in json.loads(row)
                ]
                for row in encoding(rows)
            ]
            require(
                observed["preview"] == preview,
                "Displayed preview differs from independent source calculation",
            )
            require(report["plan"]["nodes"], "Actual plan missing")
            checks += 1
        comparisons = result["comparisons"]
        required = {"all_variants"} if name == "write" else {"sqlite_indexed", "duckdb"}
        require(set(comparisons) == required, "Missing comparison verdict")
        for key, comparison in comparisons.items():
            require(
                comparison["verdict"]
                == ("different" if name == "division" and key == "duckdb" else "equal"),
                "Wrong semantic verdict",
            )
    return {
        "format": "quarry-independent-reference-v1",
        "source_sha256": source["raw_sha256"],
        "canonical_sha256": canonical,
        "rows_independently_normalized": count,
        "engine_results_or_write_trials_checked": checks,
        "cases": 6,
        "passed": True,
        "scope": "Independent Python standard-library CSV calculations; full canonical row digest plus all five read cases across three engines and all fifteen write-trial row hashes. No timing ranking asserted.",
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--report", type=Path, default=ROOT / "docs/validation/experiments.json"
    )
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    result = validate(json.loads(args.report.read_text(encoding="utf-8")), reference())
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
