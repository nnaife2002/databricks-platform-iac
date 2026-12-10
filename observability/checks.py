"""Freshness, volume and schema-drift checks over Delta Lake tables.

Each check returns a :class:`CheckResult` with a status of ``"pass"``,
``"warn"`` or ``"fail"``. The module reads tables with delta-rs
(``deltalake``), so it runs anywhere Python runs — CI, a laptop, or a
Databricks job cluster — with no JVM and no Spark session.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
from deltalake import DeltaTable

STATUS_PASS = "pass"
STATUS_WARN = "warn"
STATUS_FAIL = "fail"


@dataclass
class CheckResult:
    """One check against one table."""

    table: str
    check: str
    status: str
    detail: str
    observed: Any = None
    expected: Any = None
    checked_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())

    @property
    def passed(self) -> bool:
        return self.status == STATUS_PASS

    def to_dict(self) -> dict[str, Any]:
        return {
            "table": self.table,
            "check": self.check,
            "status": self.status,
            "detail": self.detail,
            "observed": self.observed,
            "expected": self.expected,
            "checked_at": self.checked_at,
        }


def canonical_type(arrow_type: pa.DataType) -> str:
    """Map an Arrow type to the canonical name used in data contracts.

    This is what makes contract comparison robust: ``timestamp[us,
    tz=UTC]`` and ``timestamp[ns]`` are both just ``"timestamp"`` here,
    and ``int64`` is ``"bigint"``.
    """
    if pa.types.is_timestamp(arrow_type):
        return "timestamp"
    if pa.types.is_date(arrow_type):
        return "date"
    if pa.types.is_int64(arrow_type):
        return "bigint"
    if pa.types.is_int32(arrow_type):
        return "int"
    if pa.types.is_int16(arrow_type):
        return "smallint"
    if pa.types.is_int8(arrow_type):
        return "tinyint"
    if pa.types.is_float64(arrow_type):
        return "double"
    if pa.types.is_float32(arrow_type):
        return "float"
    if pa.types.is_boolean(arrow_type):
        return "boolean"
    if pa.types.is_string(arrow_type) or pa.types.is_large_string(arrow_type):
        return "string"
    if pa.types.is_binary(arrow_type):
        return "binary"
    if pa.types.is_decimal(arrow_type):
        return f"decimal({arrow_type.precision},{arrow_type.scale})"
    return str(arrow_type)


def load_table(table_path: str | Path) -> DeltaTable:
    """Open a Delta table, raising a clear error if the path is not one."""
    path = str(table_path)
    try:
        return DeltaTable(path)
    except Exception as exc:  # noqa: BLE001 - re-raised with context
        raise ValueError(f"{path} is not a readable Delta table: {exc}") from exc


def table_schema(table_path: str | Path) -> dict[str, str]:
    """Return the table's schema as {column_name: canonical_type}.

    The schema is taken from the PyArrow dataset view, which is lazy
    (no data is read) and returns genuine ``pyarrow`` types. Note:
    ``DeltaTable.schema().to_arrow()`` returns arro3 types in
    deltalake 1.x, which pyarrow's ``pa.types`` helpers cannot inspect.
    """
    arrow_schema = load_table(table_path).to_pyarrow_dataset().schema
    return {field.name: canonical_type(field.type) for field in arrow_schema}


def row_count(table_path: str | Path) -> int:
    return load_table(table_path).to_pyarrow_dataset().count_rows()


def check_freshness(
    table_path: str | Path,
    timestamp_column: str,
    max_age_hours: float,
    *,
    now: datetime | None = None,
) -> CheckResult:
    """Fail if the newest row is older than ``max_age_hours``.

    The timestamp column must hold timezone-aware timestamps. A table
    with no rows, or a missing timestamp column, fails — silently
    passing an empty table would hide a broken pipeline.
    """
    table = str(table_path)
    now = now or datetime.now(timezone.utc)
    try:
        arrow_table = load_table(table_path).to_pyarrow_table(columns=[timestamp_column])
    except Exception as exc:  # noqa: BLE001 - missing column surfaces here
        return CheckResult(table, "freshness", STATUS_FAIL, f"cannot read '{timestamp_column}': {exc}")

    if arrow_table.num_rows == 0:
        return CheckResult(table, "freshness", STATUS_FAIL, "table is empty, no rows to check freshness against")

    newest = pc.max(arrow_table.column(timestamp_column)).as_py()
    if newest is None:
        return CheckResult(table, "freshness", STATUS_FAIL, f"all values in '{timestamp_column}' are null")

    if newest.tzinfo is None:
        newest = newest.replace(tzinfo=timezone.utc)
    age_hours = (now - newest).total_seconds() / 3600
    status = STATUS_PASS if age_hours <= max_age_hours else STATUS_FAIL
    return CheckResult(
        table,
        "freshness",
        status,
        f"newest row is {age_hours:.2f}h old (SLA {max_age_hours}h)",
        observed=round(age_hours, 2),
        expected=max_age_hours,
    )


def check_volume(
    table_path: str | Path,
    min_rows: int | None = None,
    max_rows: int | None = None,
) -> CheckResult:
    """Fail if the row count is outside the expected band.

    A sudden drop usually means an upstream feed failed; a sudden jump
    usually means a duplicate load or a bad join. Both are worth failing on.
    """
    table = str(table_path)
    count = row_count(table_path)
    if min_rows is not None and count < min_rows:
        return CheckResult(
            table, "volume", STATUS_FAIL,
            f"{count} rows is below the minimum of {min_rows}",
            observed=count, expected=min_rows,
        )
    if max_rows is not None and count > max_rows:
        return CheckResult(
            table, "volume", STATUS_FAIL,
            f"{count} rows is above the maximum of {max_rows}",
            observed=count, expected=max_rows,
        )
    band = f"{min_rows or 0}..{max_rows or 'unbounded'}"
    return CheckResult(
        table, "volume", STATUS_PASS,
        f"{count} rows within expected band {band}",
        observed=count, expected=band,
    )


def check_schema_drift(
    table_path: str | Path,
    expected_schema: dict[str, str],
) -> CheckResult:
    """Fail on breaking schema changes; warn on additive ones.

    Breaking: a column was removed, or a column changed type.
    Non-breaking (warning): a column was added. Added columns are
    reported, not failed, so a producer can evolve a table without
    breaking every consumer — but the warning makes the change visible.
    """
    table = str(table_path)
    actual = table_schema(table_path)

    removed = sorted(set(expected_schema) - set(actual))
    changed = sorted(
        col for col in expected_schema
        if col in actual and actual[col] != expected_schema[col]
    )
    added = sorted(set(actual) - set(expected_schema))

    if removed or changed:
        problems = []
        problems += [f"removed column '{col}' (was {expected_schema[col]})" for col in removed]
        problems += [
            f"column '{col}' changed type {expected_schema[col]} -> {actual[col]}"
            for col in changed
        ]
        return CheckResult(
            table, "schema_drift", STATUS_FAIL,
            "breaking schema change: " + "; ".join(problems),
            observed={"removed": removed, "changed": changed, "added": added},
            expected=expected_schema,
        )
    if added:
        return CheckResult(
            table, "schema_drift", STATUS_WARN,
            "non-breaking change: added column(s) " + ", ".join(f"'{col}' ({actual[col]})" for col in added),
            observed={"added": added},
            expected=expected_schema,
        )
    return CheckResult(
        table, "schema_drift", STATUS_PASS,
        f"schema matches contract ({len(actual)} columns)",
        observed={"columns": sorted(actual)},
        expected=expected_schema,
    )


def run_checks(table_path: str | Path, config: dict[str, Any]) -> list[CheckResult]:
    """Run all three checks for one table from a single config dict.

    ``config`` is the parsed data-contract YAML for the table (see
    ``contracts/``). Keys used: ``freshness.timestamp_column``,
    ``freshness.max_age_hours``, ``volume.min_rows``,
    ``volume.max_rows`` and ``columns``.
    """
    table = str(table_path)
    results: list[CheckResult] = []

    freshness = config.get("freshness") or {}
    if freshness.get("timestamp_column"):
        results.append(
            check_freshness(
                table,
                freshness["timestamp_column"],
                float(freshness.get("max_age_hours", 24)),
            )
        )

    volume = config.get("volume") or {}
    if volume:
        results.append(
            check_volume(table, volume.get("min_rows"), volume.get("max_rows"))
        )

    columns = config.get("columns") or []
    if columns:
        expected = {col["name"]: col["type"] for col in columns}
        results.append(check_schema_drift(table, expected))

    return results
