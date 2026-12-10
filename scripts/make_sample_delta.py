"""Create small sample Delta tables for local development and CI.

Writes ``examples/sample_delta/customers`` and
``examples/sample_delta/orders`` using delta-rs, with fresh ``updated_at``
timestamps so the freshness check passes. The sample data is generated,
not committed — run this script after a clean clone, or let CI do it.

Usage:
    python scripts/make_sample_delta.py [--output-dir examples/sample_delta]
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pyarrow as pa
from deltalake import write_deltalake


def build_tables(output_dir: Path) -> dict[str, Path]:
    now = datetime.now(timezone.utc)
    fresh = now - timedelta(hours=2)  # inside the 24h freshness SLA

    customers = pa.table(
        {
            "customer_id": pa.array([1, 2, 3], type=pa.int64()),
            "email": pa.array(["ada@example.com", "grace@example.com", "alan@example.com"], type=pa.string()),
            "country_code": pa.array(["GB", "GB", "NG"], type=pa.string()),
            "updated_at": pa.array([fresh, fresh, fresh], type=pa.timestamp("us", tz="UTC")),
        }
    )
    orders = pa.table(
        {
            "order_id": pa.array([101, 102, 103, 104], type=pa.int64()),
            "customer_id": pa.array([1, 1, 2, 3], type=pa.int64()),
            "amount_gbp": pa.array([49.99, 12.50, 199.00, 7.25], type=pa.float64()),
            "updated_at": pa.array([fresh, fresh, fresh, fresh], type=pa.timestamp("us", tz="UTC")),
        }
    )

    paths = {}
    for name, table in (("customers", customers), ("orders", orders)):
        path = output_dir / name
        write_deltalake(str(path), table, mode="overwrite")
        paths[name] = path
        print(f"Wrote {table.num_rows} rows to {path}")
    return paths


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output-dir",
        default="examples/sample_delta",
        help="Directory to write the sample Delta tables into.",
    )
    args = parser.parse_args()
    build_tables(Path(args.output_dir))


if __name__ == "__main__":
    main()
