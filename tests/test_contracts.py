"""Tests for the CI data-contract enforcement (scripts/check_contracts.py)."""

from datetime import datetime, timedelta, timezone

import pyarrow as pa
import pytest
from deltalake import write_deltalake

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.check_contracts import check_contract, load_contract  # noqa: E402

NOW = datetime.now(timezone.utc) - timedelta(hours=1)


def make_customers(path, **overrides):
    """Build a customers Delta table; overrides replace whole columns."""
    data = {
        "customer_id": pa.array([1, 2, 3], type=pa.int64()),
        "email": pa.array(["a@example.com", "b@example.com", "c@example.com"], type=pa.string()),
        "country_code": pa.array(["GB", "GB", "NG"], type=pa.string()),
        "updated_at": pa.array([NOW, NOW, NOW], type=pa.timestamp("us", tz="UTC")),
    }
    data.update(overrides)
    write_deltalake(str(path), pa.table(data), mode="overwrite")
    return path


CONTRACT = {
    "table": "customers",
    "owner": "data-platform",
    "primary_key": ["customer_id"],
    "freshness": {"timestamp_column": "updated_at", "max_age_hours": 24},
    "volume": {"min_rows": 1, "max_rows": 1000000},
    "columns": [
        {"name": "customer_id", "type": "bigint", "nullable": False},
        {"name": "email", "type": "string", "nullable": False},
        {"name": "country_code", "type": "string", "nullable": True},
        {"name": "updated_at", "type": "timestamp", "nullable": False},
    ],
}


def test_matching_table_satisfies_contract(tmp_path):
    table = make_customers(tmp_path / "t")
    assert check_contract(str(table), CONTRACT) == []


def test_removed_column_is_a_breaking_change(tmp_path):
    table = tmp_path / "t"
    # Build the table without the country_code column entirely.
    write_deltalake(
        str(table),
        pa.table(
            {
                "customer_id": pa.array([1, 2, 3], type=pa.int64()),
                "email": pa.array(["a@example.com", "b@example.com", "c@example.com"], type=pa.string()),
                "updated_at": pa.array([NOW, NOW, NOW], type=pa.timestamp("us", tz="UTC")),
            }
        ),
        mode="overwrite",
    )
    breaking = check_contract(str(table), CONTRACT)
    assert any("country_code" in b and "missing" in b for b in breaking)


def test_type_change_is_a_breaking_change(tmp_path):
    table = make_customers(
        tmp_path / "t",
        customer_id=pa.array(["1", "2", "3"], type=pa.string()),
    )
    breaking = check_contract(str(table), CONTRACT)
    assert any("customer_id" in b and "bigint -> string" in b for b in breaking)


def test_null_in_non_nullable_column_is_a_breaking_change(tmp_path):
    table = make_customers(
        tmp_path / "t",
        email=pa.array(["a@example.com", None, "c@example.com"], type=pa.string()),
    )
    breaking = check_contract(str(table), CONTRACT)
    assert any("email" in b and "null" in b for b in breaking)


def test_duplicate_primary_key_is_a_breaking_change(tmp_path):
    table = make_customers(
        tmp_path / "t",
        customer_id=pa.array([1, 1, 3], type=pa.int64()),
    )
    breaking = check_contract(str(table), CONTRACT)
    assert any("customer_id" in b and "duplicate" in b for b in breaking)


def test_added_column_is_a_warning_not_a_failure(tmp_path, capsys):
    table = make_customers(
        tmp_path / "t",
        loyalty_points=pa.array([10, 20, 30], type=pa.int64()),
    )
    breaking = check_contract(str(table), CONTRACT)
    assert breaking == []
    assert "loyalty_points" in capsys.readouterr().out


def test_invalid_contract_file_is_rejected(tmp_path):
    bad = tmp_path / "bad.yaml"
    bad.write_text("table: customers\ncolumns:\n  - name: customer_id\n    type: not_a_type\n")
    with pytest.raises(ValueError, match="unknown type"):
        load_contract(bad)


if __name__ == "__main__":
    pytest.main([__file__])
