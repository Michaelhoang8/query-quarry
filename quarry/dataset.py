"""Checked ingestion into SQLite and DuckDB from the same pinned public bytes."""

import csv
import gzip
import hashlib
import json
import os
import re
import sqlite3
import tempfile
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

import duckdb

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "data"
FORMAT = "quarry-dataset-v2"
SOURCE_FIELDS = [
    "permitnum",
    "statuscurrent",
    "applieddate",
    "issueddate",
    "completeddate",
    "permittype",
    "permitclassgroup",
    "workclassgroup",
    "communitycode",
    "communityname",
    "housingunits",
    "estprojectcost",
    "totalsqft",
]
COLUMNS = [
    "row_id",
    "permit_id",
    "status",
    "applied_date",
    "issued_date",
    "completed_date",
    "permit_type",
    "permit_class",
    "work_class",
    "community_code",
    "community_name",
    "housing_units",
    "cost_cents",
    "area_hundredths_sqft",
]
INTEGER_COLUMNS = {"row_id", "housing_units", "cost_cents", "area_hundredths_sqft"}
SCHEMA = """
CREATE TABLE permits (
 row_id BIGINT PRIMARY KEY, permit_id VARCHAR NOT NULL, status VARCHAR,
 applied_date VARCHAR NOT NULL, issued_date VARCHAR, completed_date VARCHAR,
 permit_type VARCHAR, permit_class VARCHAR, work_class VARCHAR,
 community_code VARCHAR, community_name VARCHAR, housing_units BIGINT NOT NULL,
 cost_cents BIGINT, area_hundredths_sqft BIGINT);
CREATE TABLE communities (
 code VARCHAR PRIMARY KEY, display_name VARCHAR, observed_name_variants BIGINT NOT NULL,
 source_permit_count BIGINT NOT NULL);
"""
INDEXES = {
    "community_date": "CREATE INDEX idx_community_date ON permits(community_code,applied_date,permit_id,cost_cents)",
    "status_date": "CREATE INDEX idx_status_date ON permits(status,applied_date,permit_id)",
    "cost": "CREATE INDEX idx_cost ON permits(cost_cents DESC,permit_id)",
}


def sha_file(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def source_manifest():
    return json.loads((DATA / "source.json").read_text(encoding="utf-8"))


def verify_source():
    manifest = source_manifest()
    source = DATA / "calgary-permits.csv.gz"
    if sha_file(source) != manifest["gzip_sha256"]:
        raise ValueError("Pinned gzip bytes do not match their manifest")
    digest, length = hashlib.sha256(), 0
    with gzip.open(source, "rb") as stream:
        for chunk in iter(lambda: stream.read(1 << 20), b""):
            length += len(chunk)
            if length > 160_000_000:
                raise ValueError("Uncompressed source exceeds its 160 MB bound")
            digest.update(chunk)
    if length != manifest["raw_bytes"] or digest.hexdigest() != manifest["raw_sha256"]:
        raise ValueError("Pinned CSV bytes do not match their manifest")
    if manifest["columns"] != SOURCE_FIELDS:
        raise ValueError("Pinned source schema differs from this importer")
    return manifest


def source_date(value):
    if not value:
        return None
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T00:00:00\.000", value):
        raise ValueError(
            "Expected a source civil date at midnight; refusing to discard a time"
        )
    return date.fromisoformat(value[:10]).isoformat()


def scaled_integer(value, places, nullable=True):
    if value == "":
        if nullable:
            return None
        raise ValueError("Required numeric source value is missing")
    if not isinstance(value, str) or len(value) > 256:
        raise ValueError("Decimal source text exceeds its bound")
    try:
        number = Decimal(value)
    except InvalidOperation as error:
        raise ValueError("Invalid decimal source value") from error
    if not number.is_finite():
        raise ValueError("Source value exceeds the exact scaled-integer profile")
    sign, digits, exponent = number.as_tuple()
    coefficient = int("".join(map(str, digits)))
    if coefficient == 0:
        return 0
    shift = exponent + places
    # Work on the coefficient/exponent, never context-rounded Decimal arithmetic.
    if shift >= 0:
        if len(digits) + shift > 16:
            raise ValueError("Source value exceeds the exact scaled-integer profile")
        scaled = coefficient * 10**shift
    else:
        if -shift > len(digits):
            raise ValueError("Source has a nonzero fractional scaled unit")
        scaled, remainder = divmod(coefficient, 10 ** (-shift))
        if remainder:
            raise ValueError("Source has a nonzero fractional scaled unit")
    if scaled > 2**53 - 1:
        raise ValueError("Source value exceeds the exact scaled-integer profile")
    return -scaled if sign else scaled


def canonical_record(row, index):
    if set(row) != set(SOURCE_FIELDS) or None in row:
        raise ValueError("CSV row has unexpected fields")
    for value in row.values():
        if (
            not isinstance(value, str)
            or len(value) > 256
            or value == "\\N"
            or any(ord(c) < 32 for c in value)
        ):
            raise ValueError("Source text exceeds the bounded printable-text profile")
    if not re.fullmatch(r"[A-Z0-9-]{1,32}", row["permitnum"]):
        raise ValueError("Invalid permit identifier")
    applied = source_date(row["applieddate"])
    if not applied or not "2000-01-01" <= applied < "2026-01-01":
        raise ValueError("Source row is outside the pinned application-date interval")
    return (
        index,
        row["permitnum"],
        row["statuscurrent"] or None,
        applied,
        source_date(row["issueddate"]),
        source_date(row["completeddate"]),
        row["permittype"] or None,
        row["permitclassgroup"] or None,
        row["workclassgroup"] or None,
        row["communitycode"] or None,
        row["communityname"] or None,
        scaled_integer(row["housingunits"], 0, False),
        scaled_integer(row["estprojectcost"], 2),
        scaled_integer(row["totalsqft"], 2),
    )


def row_bytes(row):
    return (
        json.dumps(
            list(row), ensure_ascii=False, separators=(",", ":"), allow_nan=False
        )
        + "\n"
    ).encode("utf-8")


def database_digest(connection):
    digest = hashlib.sha256()
    cursor = connection.execute(
        "SELECT " + ",".join(COLUMNS) + " FROM permits ORDER BY row_id"
    )
    count = 0
    while rows := cursor.fetchmany(4096):
        for row in rows:
            digest.update(row_bytes(row))
            count += 1
    return digest.hexdigest(), count


def verify_prepared(destination):
    destination = Path(destination)
    saved = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    source = source_manifest()
    if (
        saved.get("format") != FORMAT
        or saved.get("source_sha256") != source["raw_sha256"]
        or saved.get("rows") != source["rows"]
        or not isinstance(saved.get("canonical_sha256"), str)
        or not re.fullmatch(r"[a-f0-9]{64}", saved["canonical_sha256"])
        or not isinstance(saved.get("files_sha256"), dict)
        or set(saved["files_sha256"]) != {"rowstore.sqlite", "columnstore.duckdb"}
    ):
        raise ValueError("Prepared manifest does not bind the complete pinned dataset")
    for name, fingerprint in saved["files_sha256"].items():
        if sha_file(destination / name) != fingerprint:
            raise ValueError("Prepared database changed: " + name)
    return saved


def prepare(workspace):
    """Caller owns WorkspaceLock. Publish complete checked files by directory rename."""
    workspace = Path(workspace).resolve()
    destination = workspace / "dataset"
    manifest = verify_source()
    if destination.exists():
        return verify_prepared(destination)
    workspace.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="prepare-", dir=workspace) as temporary:
        staging = Path(temporary)
        sqlite_path = staging / "rowstore.sqlite"
        csv_path = staging / "canonical.csv"
        digest = hashlib.sha256()
        communities = defaultdict(Counter)
        stats = {
            "null_cost": 0,
            "negative_cost": 0,
            "negative_units": 0,
            "negative_area": 0,
            "null_community_code": 0,
            "cost_cents_sum": 0,
            "housing_units_sum": 0,
        }
        count, previous = 0, None
        connection = sqlite3.connect(sqlite_path)
        try:
            connection.executescript(SCHEMA)
            with (
                connection,
                gzip.open(
                    DATA / "calgary-permits.csv.gz",
                    "rt",
                    encoding="utf-8-sig",
                    newline="",
                ) as source,
                csv_path.open("w", encoding="utf-8", newline="") as target,
            ):
                reader, writer = (
                    csv.DictReader(source),
                    csv.writer(target, lineterminator="\n"),
                )
                if reader.fieldnames != SOURCE_FIELDS:
                    raise ValueError("CSV header differs from the pinned projection")
                writer.writerow(COLUMNS)
                batch = []
                for index, original in enumerate(reader, 1):
                    row = canonical_record(original, index)
                    if previous is not None and row[1] <= previous:
                        raise ValueError("Source permit IDs are not unique and ordered")
                    previous, count = row[1], index
                    digest.update(row_bytes(row))
                    batch.append(row)
                    writer.writerow(
                        ["\\N" if value is None else value for value in row]
                    )
                    if row[9] is not None:
                        communities[row[9]][row[10]] += 1
                    stats["null_community_code"] += row[9] is None
                    stats["null_cost"] += row[12] is None
                    stats["negative_cost"] += row[12] is not None and row[12] < 0
                    stats["negative_units"] += row[11] < 0
                    stats["negative_area"] += row[13] is not None and row[13] < 0
                    stats["cost_cents_sum"] += row[12] or 0
                    stats["housing_units_sum"] += row[11]
                    if len(batch) == 4096:
                        connection.executemany(
                            "INSERT INTO permits VALUES ("
                            + ",".join(["?"] * len(COLUMNS))
                            + ")",
                            batch,
                        )
                        batch.clear()
                if batch:
                    connection.executemany(
                        "INSERT INTO permits VALUES ("
                        + ",".join(["?"] * len(COLUMNS))
                        + ")",
                        batch,
                    )
                if count != manifest["rows"]:
                    raise ValueError("Source row count differs from the manifest")
                dimension = []
                for code, names in sorted(communities.items()):
                    label = sorted(names, key=lambda name: (-names[name], name or ""))[
                        0
                    ]
                    dimension.append((code, label, len(names), sum(names.values())))
                connection.executemany(
                    "INSERT INTO communities VALUES (?,?,?,?)", dimension
                )
            connection.execute("ANALYZE")
            connection.commit()
            expected = digest.hexdigest()
            if database_digest(connection) != (expected, count):
                raise ValueError("SQLite round trip changed canonical values")
            if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("SQLite integrity check failed")
        finally:
            connection.close()
        columnar = duckdb.connect(
            str(staging / "columnstore.duckdb"),
            config={"threads": "2", "memory_limit": "256MB"},
        )
        try:
            columnar.execute(SCHEMA)
            columns = {
                name: "BIGINT" if name in INTEGER_COLUMNS else "VARCHAR"
                for name in COLUMNS
            }
            columnar.execute(
                "INSERT INTO permits SELECT * FROM read_csv(?, header=true, columns=?, nullstr='\\N')",
                [str(csv_path), columns],
            )
            columnar.executemany("INSERT INTO communities VALUES (?,?,?,?)", dimension)
            columnar.execute("ANALYZE")
            if database_digest(columnar) != (expected, count):
                raise ValueError("DuckDB round trip changed canonical values")
            columnar.execute("CHECKPOINT")
        finally:
            columnar.close()
        csv_path.unlink()
        output = {
            "format": FORMAT,
            "source_sha256": manifest["raw_sha256"],
            "canonical_sha256": expected,
            "rows": count,
            "community_rows": len(dimension),
            "diagnostics": stats,
            "created_at_utc": datetime.now(timezone.utc).isoformat(),
            "sqlite_version": sqlite3.sqlite_version,
            "duckdb_version": duckdb.__version__,
            "files_sha256": {
                name: sha_file(staging / name)
                for name in ("rowstore.sqlite", "columnstore.duckdb")
            },
        }
        (staging / "manifest.json").write_text(
            json.dumps(output, indent=2) + "\n", encoding="utf-8"
        )
        # Rename the entire directory once; no partially prepared active dataset is visible.
        os.replace(staging, destination)
    return output
