"""Enforce a data contract against a Delta table in CI.

Compares the contract YAML with the table's actual schema and data:

Breaking changes (exit code 1 — the build fails):
  - a contracted column is missing from the table
  - a column changed type
  - a column the contract marks ``nullable: false`` contains nulls
  - a primary-key value appears more than once

Non-breaking changes (warning only, exit code 0):
  - a new column was added (producers may evolve a table, but the
    change is reported so consumers can notice it)

Usage:
    python scripts/check_contracts.py --table examples/sample_delta/customers \\
        --contract contracts/customers.yaml
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pyarrow.compute as pc
import yaml

# Allow running from the repository root without installing the package.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from observability.checks import canonical_type, load_table  # noqa: E402

VALID_TYPES = {
    "bigint", "int", "smallint", "tinyint", "double", "float",
    "boolean", "string", "binary", "date", "timestamp",
}


def load_contract(path: Path) -> dict:
    """Load and validate the structure of a contract file."""
    with path.open() as fh:
        contract = yaml.safe_load(fh)
    errors = []
    if not isinstance(contract, dict):
        raise ValueError(f"{path}: contract must be a YAML mapping")
    if "table" not in contract:
        errors.append("missing required key 'table'")
    columns = contract.get("columns")
    if not columns:
        errors.append("missing required key 'columns' (at least one column)")
    else:
        for column in columns:
            if "name" not in column or "type" not in column:
                errors.append(f"column entry {column!r} must have 'name' and 'type'")
            elif column["type"] not in VALID_TYPES and not column["type"].startswith("decimal("):
                errors.append(f"column '{column['name']}': unknown type '{column['type']}'")
    if errors:
        raise ValueError(f"{path}: invalid contract — " + "; ".join(errors))
    return contract


def check_contract(table_path: str, contract: dict) -> list[str]:
    """Return a list of breaking-change descriptions (empty means pass)."""
    breaking: list[str] = []
    warnings: list[str] = []

    expected = {col["name"]: col["type"] for col in contract["columns"]}
    table = load_table(table_path)
    # PyArrow dataset schema: genuine pyarrow types, lazily read.
    arrow_schema = table.to_pyarrow_dataset().schema
    actual = {field.name: canonical_type(field.type) for field in arrow_schema}

    for name, expected_type in expected.items():
        if name not in actual:
            breaking.append(f"missing column '{name}' (contract expects {expected_type})")
        elif actual[name] != expected_type:
            breaking.append(
                f"column '{name}' changed type {expected_type} -> {actual[name]}"
            )
    for name in sorted(set(actual) - set(expected)):
        warnings.append(f"new column '{name}' ({actual[name]}) not in contract")

    data = table.to_pyarrow_table()
    if data.num_rows == 0:
        breaking.append("table is empty")
    else:
        for column in contract["columns"]:
            # A missing column is already reported above; only check the
            # data for columns that actually exist.
            if column["name"] not in data.column_names:
                continue
            if column.get("nullable") is False:
                nulls = pc.sum(pc.is_null(data.column(column["name"]))).as_py()
                if nulls:
                    breaking.append(
                        f"column '{column['name']}' is nullable: false but has {nulls} null value(s)"
                    )
        for key in contract.get("primary_key") or []:
            if key not in data.column_names:
                continue
            values = data.column(key).to_pylist()
            if len(values) != len(set(values)):
                breaking.append(f"primary key '{key}' has duplicate values")

    for warning in warnings:
        print(f"WARNING: {warning}")
    return breaking


def main() -> int:
    parser = argparse.ArgumentParser(description="Enforce a data contract against a Delta table.")
    parser.add_argument("--table", required=True, help="Path to the Delta table directory.")
    parser.add_argument("--contract", required=True, help="Path to the data-contract YAML file.")
    args = parser.parse_args()

    try:
        contract = load_contract(Path(args.contract))
    except ValueError as exc:
        print(f"FAIL: {exc}")
        return 1

    breaking = check_contract(args.table, contract)
    if breaking:
        print(f"FAIL: contract '{contract['table']}' is broken by {args.table}:")
        for problem in breaking:
            print(f"  - {problem}")
        return 1

    print(f"PASS: {args.table} satisfies contract '{contract['table']}'.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
