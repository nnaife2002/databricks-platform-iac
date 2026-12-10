"""Tests for the observability checks (freshness, volume, schema drift)."""

from datetime import datetime, timedelta, timezone

import pyarrow as pa
import pytest
from deltalake import write_deltalake

from observability.checks import (
    check_freshness,
    check_schema_drift,
    check_volume,
    run_checks,
)

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def make_table(path, *, updated_hours_ago=(1, 1, 1), extra_column=False):
    """Build a small Delta table with an updated_at timestamp column."""
    times = [NOW - timedelta(hours=h) for h in updated_hours_ago]
    data = {
        "customer_id": pa.array([1, 2, 3], type=pa.int64()),
        "email": pa.array(["a@example.com", "b@example.com", "c@example.com"], type=pa.string()),
        "updated_at": pa.array(times, type=pa.timestamp("us", tz="UTC")),
    }
    if extra_column:
        data["loyalty_points"] = pa.array([10, 20, 30], type=pa.int64())
    write_deltalake(str(path), pa.table(data), mode="overwrite")
    return path


def test_freshness_passes_when_newest_row_is_within_sla(tmp_path):
    table = make_table(tmp_path / "t")
    result = check_freshness(table, "updated_at", 24, now=NOW)
    assert result.status == "pass"


def test_freshness_fails_when_newest_row_is_stale(tmp_path):
    table = make_table(tmp_path / "t", updated_hours_ago=(30, 31, 32))
    result = check_freshness(table, "updated_at", 24, now=NOW)
    assert result.status == "fail"
    assert "30.00h old" in result.detail


def test_freshness_fails_on_empty_table(tmp_path):
    table = tmp_path / "t"
    write_deltalake(
        str(table),
        pa.table(
            {
                "customer_id": pa.array([], type=pa.int64()),
                "updated_at": pa.array([], type=pa.timestamp("us", tz="UTC")),
            }
        ),
        mode="overwrite",
    )
    assert check_freshness(table, "updated_at", 24, now=NOW).status == "fail"


def test_freshness_fails_when_timestamp_column_is_missing(tmp_path):
    table = make_table(tmp_path / "t")
    assert check_freshness(table, "no_such_column", 24, now=NOW).status == "fail"


def test_volume_passes_within_band_and_fails_outside_it(tmp_path):
    table = make_table(tmp_path / "t")
    assert check_volume(table, min_rows=1, max_rows=10).status == "pass"
    assert check_volume(table, min_rows=10).status == "fail"
    assert check_volume(table, max_rows=2).status == "fail"


def test_schema_drift_passes_on_exact_match(tmp_path):
    table = make_table(tmp_path / "t")
    expected = {"customer_id": "bigint", "email": "string", "updated_at": "timestamp"}
    assert check_schema_drift(table, expected).status == "pass"


def test_schema_drift_warns_on_added_column_but_does_not_fail(tmp_path):
    table = make_table(tmp_path / "t", extra_column=True)
    expected = {"customer_id": "bigint", "email": "string", "updated_at": "timestamp"}
    result = check_schema_drift(table, expected)
    assert result.status == "warn"
    assert "loyalty_points" in result.detail


def test_schema_drift_fails_on_removed_column_and_type_change(tmp_path):
    table = make_table(tmp_path / "t")
    removed = check_schema_drift(
        table,
        {"customer_id": "bigint", "email": "string", "updated_at": "timestamp", "country_code": "string"},
    )
    assert removed.status == "fail"
    changed = check_schema_drift(
        table,
        {"customer_id": "string", "email": "string", "updated_at": "timestamp"},
    )
    assert changed.status == "fail"


def test_run_checks_runs_all_three_from_a_contract(tmp_path):
    # Freshness is evaluated against the real clock, so build this table
    # with timestamps relative to now rather than the fixed NOW above.
    real_now = datetime.now(timezone.utc)
    fresh = real_now - timedelta(hours=1)
    table = tmp_path / "t"
    write_deltalake(
        str(table),
        pa.table(
            {
                "customer_id": pa.array([1, 2, 3], type=pa.int64()),
                "email": pa.array(["a@example.com", "b@example.com", "c@example.com"], type=pa.string()),
                "updated_at": pa.array([fresh, fresh, fresh], type=pa.timestamp("us", tz="UTC")),
            }
        ),
        mode="overwrite",
    )
    contract = {
        "freshness": {"timestamp_column": "updated_at", "max_age_hours": 24},
        "volume": {"min_rows": 1, "max_rows": 100},
        "columns": [
            {"name": "customer_id", "type": "bigint"},
            {"name": "email", "type": "string"},
            {"name": "updated_at", "type": "timestamp"},
        ],
    }
    results = run_checks(table, contract)
    assert [r.check for r in results] == ["freshness", "volume", "schema_drift"]
    assert all(r.status == "pass" for r in results)


if __name__ == "__main__":
    pytest.main([__file__])
