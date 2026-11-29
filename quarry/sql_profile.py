"""A deliberately restricted relational SQL profile, not an OS security sandbox."""

import math
import re

import sqlglot
from sqlglot import exp

from .dataset import COLUMNS, INDEXES

NODES = {
    "Select",
    "Union",
    "Intersect",
    "Except",
    "Column",
    "Identifier",
    "From",
    "Table",
    "Where",
    "Alias",
    "TableAlias",
    "Group",
    "Having",
    "Order",
    "Ordered",
    "Limit",
    "Offset",
    "Join",
    "With",
    "CTE",
    "Subquery",
    "Distinct",
    "Star",
    "Literal",
    "Null",
    "Boolean",
    "Placeholder",
    "EQ",
    "NEQ",
    "GT",
    "GTE",
    "LT",
    "LTE",
    "And",
    "Or",
    "Not",
    "In",
    "Between",
    "Is",
    "Like",
    "Paren",
    "Neg",
    "Add",
    "Sub",
    "Mul",
    "Div",
    "Mod",
    "Case",
    "If",
    "Cast",
    "DataType",
    "DataTypeParam",
    "Count",
    "Sum",
    "Min",
    "Max",
    "Avg",
    "Abs",
    "Round",
    "Coalesce",
    "Nullif",
    "Lower",
    "Upper",
    "Length",
    "Substring",
    "Trim",
    "Window",
    "WindowSpec",
    "RowNumber",
    "Rank",
    "DenseRank",
    "Lag",
    "Lead",
}
TYPES = {"INT", "BIGINT", "SMALLINT", "DOUBLE", "FLOAT", "DECIMAL", "VARCHAR", "TEXT"}


def validate_sql(sql, parameters):
    if not isinstance(sql, str) or not 1 <= len(sql.strip()) <= 8192 or "\x00" in sql:
        raise ValueError("SQL requires 1–8,192 characters without NUL")
    if not isinstance(parameters, dict) or len(parameters) > 20:
        raise ValueError("Use at most 20 named parameters")
    for name, value in parameters.items():
        if not isinstance(name, str) or not re.fullmatch(
            r"[A-Za-z_][A-Za-z0-9_]{0,31}", name
        ):
            raise ValueError("Parameter names must be simple ASCII identifiers")
        if value is None:
            continue
        if type(value) is int and abs(value) <= 2**53 - 1:
            continue
        if type(value) is float and math.isfinite(value):
            continue
        if isinstance(value, str) and len(value) <= 200 and "\x00" not in value:
            continue
        raise ValueError(
            "Parameters must be null, short strings, finite floats or exact JavaScript integers"
        )
    try:
        statements = [
            node for node in sqlglot.parse(sql, read="duckdb") if node is not None
        ]
    except (sqlglot.errors.ParseError, RecursionError) as error:
        raise ValueError(
            "SQL could not be parsed within the supported profile"
        ) from error
    if len(statements) != 1 or not isinstance(
        statements[0], (exp.Select, exp.Union, exp.Intersect, exp.Except)
    ):
        raise ValueError("Only one SELECT/relational set query is supported")
    tree = statements[0]
    nodes = list(tree.walk())
    if len(nodes) > 500 or any(node.depth > 35 for node in nodes):
        raise ValueError("Query exceeds 500 syntax nodes or 35 nesting levels")
    ctes = {node.alias.lower() for node in nodes if isinstance(node, exp.CTE)}
    aliases = {node.alias.lower() for node in nodes if isinstance(node, exp.Alias)}
    fields = (
        set(COLUMNS)
        | {"code", "display_name", "observed_name_variants", "source_permit_count"}
        | aliases
    )
    used = set()
    for node in nodes:
        name = type(node).__name__
        if name not in NODES:
            raise ValueError(f"SQL construct {name} is outside this experiment profile")
        if isinstance(node, exp.With) and node.args.get("recursive"):
            raise ValueError("Recursive queries are outside this profile")
        if isinstance(node, exp.Table):
            if (
                not isinstance(node.this, exp.Identifier)
                or node.db
                or node.catalog
                or node.name.lower() not in {"permits", "communities"} | ctes
            ):
                raise ValueError(
                    "Queries may read only permits, communities and their CTEs"
                )
        if (
            isinstance(node, exp.Column)
            and node.name != "*"
            and node.name.lower() not in fields
        ):
            raise ValueError(f"Unknown column or explicit output alias: {node.name}")
        if isinstance(node, exp.Placeholder):
            if not node.name:
                raise ValueError("Use named $parameters, not positional placeholders")
            used.add(node.name)
        if isinstance(node, exp.Literal):
            if node.is_string and len(node.this) > 1024:
                raise ValueError("String literals are limited to 1,024 characters")
            if not node.is_string and (
                not math.isfinite(float(node.this)) or abs(float(node.this)) > 1e12
            ):
                raise ValueError("Numeric literals must be finite and bounded by 1e12")
        if isinstance(node, exp.DataType) and node.this.value not in TYPES:
            raise ValueError("Cast type is outside this numeric/text profile")
    if used != set(parameters):
        raise ValueError("Provide exactly the named parameters used by the SQL")
    return sql


def validate_request(data):
    if not isinstance(data, dict):
        raise ValueError("Expected an experiment object")
    common = {"kind", "name", "request_key", "indexes", "runs"}
    kind = data.get("kind")
    required = common | ({"sql", "parameters"} if kind == "read" else {"batch_size"})
    if (
        not isinstance(kind, str)
        or kind not in {"read", "write"}
        or set(data) != required
    ):
        raise ValueError(
            "Experiment fields differ from the documented read/write contract"
        )
    for key in ("name", "request_key"):
        value = data[key]
        if (
            not isinstance(value, str)
            or not 1 <= len(value.strip()) <= 100
            or any(ord(c) < 32 for c in value)
        ):
            raise ValueError(f"{key} requires 1–100 printable characters")
    if not re.fullmatch(r"[A-Za-z0-9_.:-]{1,100}", data["request_key"]):
        raise ValueError("Request keys use ASCII letters, numbers or _ . : -")
    indexes = data["indexes"]
    if (
        not isinstance(indexes, list)
        or any(not isinstance(key, str) or key not in INDEXES for key in indexes)
        or len(set(indexes)) != len(indexes)
    ):
        raise ValueError("Choose unique known SQLite indexes")
    if type(data["runs"]) is not int or not 3 <= data["runs"] <= 7:
        raise ValueError("Use 3–7 measured repetitions")
    if kind == "read":
        validate_sql(data["sql"], data["parameters"])
    elif type(data["batch_size"]) is not int or not 1 <= data["batch_size"] <= 1000:
        raise ValueError("Write batches require 1–1,000 rows")
    return {**data, "indexes": sorted(indexes)}
