# Databricks notebook source
# MAGIC %md
# MAGIC # Daily observability checks
# MAGIC
# MAGIC Runs freshness, volume and schema-drift checks over the tables in a
# MAGIC schema and writes one row per check into
# MAGIC `<catalog>.observability.check_results`. This is the scheduled,
# MAGIC workspace-side version of the checks in `observability/checks.py`
# MAGIC (the Python module is the local / CI version of the same logic).
# MAGIC
# MAGIC Widgets:
# MAGIC - `catalog` — Unity Catalog catalog to check (default: platform)
# MAGIC - `schema` — schema to check (default: gold)
# MAGIC - `max_age_hours` — freshness SLA in hours (default: 24)

# COMMAND ----------

from datetime import datetime, timezone

from pyspark.sql import functions as F

catalog = dbutils.widgets.get("catalog") or "platform"
schema = dbutils.widgets.get("schema") or "gold"
max_age_hours = int(dbutils.widgets.get("max_age_hours") or 24)

# COMMAND ----------

# MAGIC %md
# MAGIC ## Discover tables and check them

# COMMAND ----------

tables = [row.tableName for row in spark.sql(f"SHOW TABLES IN {catalog}.{schema}").collect()]

results = []
checked_at = datetime.now(timezone.utc).isoformat()

for table in tables:
    full_name = f"{catalog}.{schema}.{table}"
    df = spark.table(full_name)

    # --- Freshness: newest value of the updated_at column -----------------
    if "updated_at" in df.columns:
        newest = df.agg(F.max("updated_at").alias("newest")).first()["newest"]
        if newest is None:
            results.append((full_name, "freshness", "fail", "table is empty", None, checked_at))
        else:
            age_hours = (datetime.now(timezone.utc) - newest.replace(tzinfo=timezone.utc)).total_seconds() / 3600
            status = "pass" if age_hours <= max_age_hours else "fail"
            results.append(
                (full_name, "freshness", status, f"newest row is {age_hours:.1f}h old (SLA {max_age_hours}h)", age_hours, checked_at)
            )
    else:
        results.append((full_name, "freshness", "warn", "no updated_at column, freshness not checked", None, checked_at))

    # --- Volume: row count --------------------------------------------------
    row_count = df.count()
    status = "pass" if row_count > 0 else "fail"
    results.append((full_name, "volume", status, f"{row_count} rows", row_count, checked_at))

    # --- Schema drift: compare against the expected columns ----------------
    # Expected columns are stored in a Delta table maintained alongside the
    # data contracts (see contracts/ in the repository). A missing column or
    # a type change is a failure; an added column is a warning.
    expected = {
        row["column_name"]: row["data_type"]
        for row in spark.sql(
            f"SELECT column_name, data_type FROM {catalog}.observability.expected_schemas "
            f"WHERE table_name = '{table}'"
        ).collect()
    }
    actual = {field.name: field.dataType.simpleString() for field in df.schema.fields}
    for column, expected_type in expected.items():
        if column not in actual:
            results.append((full_name, "schema_drift", "fail", f"column {column} missing (expected {expected_type})", None, checked_at))
        elif actual[column] != expected_type:
            results.append(
                (full_name, "schema_drift", "fail", f"column {column} changed type {expected_type} -> {actual[column]}", None, checked_at)
            )
    for column in actual:
        if column not in expected:
            results.append((full_name, "schema_drift", "warn", f"new column {column} ({actual[column]}) not in contract", None, checked_at))

# COMMAND ----------

# MAGIC %md
# MAGIC ## Persist results and fail the run if any check failed

# COMMAND ----------

results_df = spark.createDataFrame(
    results,
    ["table_name", "check", "status", "detail", "observed", "checked_at"],
)
results_df.write.format("delta").mode("append").saveAsTable(f"{catalog}.observability.check_results")

failed = [r for r in results if r[2] == "fail"]
warned = [r for r in results if r[2] == "warn"]
print(f"{len(results)} checks run: {len(results) - len(failed) - len(warned)} passed, {len(warned)} warnings, {len(failed)} failures")
for table_name, check, status, detail, _observed, _checked_at in failed:
    print(f"FAIL {table_name} [{check}]: {detail}")

if failed:
    raise RuntimeError(f"{len(failed)} observability check(s) failed — see {catalog}.observability.check_results")
