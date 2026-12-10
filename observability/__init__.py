"""Data-observability checks over Delta Lake tables.

The checks run locally against Delta tables using delta-rs (no Spark or
JVM needed), which makes them runnable in CI and on a laptop. The same
three checks — freshness, volume, schema drift — are implemented for
Spark in ``terraform/files/observability_job.py`` for the scheduled
Databricks job.
"""

from observability.alerts import emit_alerts, format_json, format_report, worst_status
from observability.checks import (
    CheckResult,
    check_freshness,
    check_schema_drift,
    check_volume,
    run_checks,
)

__all__ = [
    "CheckResult",
    "check_freshness",
    "check_schema_drift",
    "check_volume",
    "emit_alerts",
    "format_json",
    "format_report",
    "run_checks",
    "worst_status",
]
