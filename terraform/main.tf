# ---------------------------------------------------------------------------
# Unity Catalog: one catalog, medallion schemas, plus a schema that holds
# the output of the observability checks themselves.
# ---------------------------------------------------------------------------

resource "databricks_catalog" "platform" {
  name          = var.catalog_name
  comment       = "Platform catalog for the medallion lakehouse (${var.environment}). Managed by Terraform."
  force_destroy = var.environment != "prod"
}

resource "databricks_schema" "bronze" {
  catalog_name  = databricks_catalog.platform.name
  name          = "bronze"
  comment       = "Raw ingested data, as landed. No business logic here."
  force_destroy = var.environment != "prod"
}

resource "databricks_schema" "silver" {
  catalog_name  = databricks_catalog.platform.name
  name          = "silver"
  comment       = "Cleaned, deduplicated and conformed data. Data-quality expectations enforced at write time."
  force_destroy = var.environment != "prod"
}

resource "databricks_schema" "gold" {
  catalog_name  = databricks_catalog.platform.name
  name          = "gold"
  comment       = "Governed, business-ready aggregates and the semantic layer. The only schema most consumers read."
  force_destroy = var.environment != "prod"
}

resource "databricks_schema" "observability" {
  catalog_name  = databricks_catalog.platform.name
  name          = "observability"
  comment       = "Results of the freshness, volume and schema-drift checks, one row per check per run."
  force_destroy = var.environment != "prod"
}

# ---------------------------------------------------------------------------
# Service principal for the observability job: read-only by design.
# The secret for this principal must be created outside Terraform
# (workspace UI, or Azure Key Vault + a secret scope) and must never be
# committed to this repository.
# ---------------------------------------------------------------------------

resource "databricks_service_principal" "observability" {
  display_name = "observability-${var.environment}"
}

resource "databricks_grants" "catalog_read" {
  catalog = databricks_catalog.platform.name

  grant {
    principal  = databricks_service_principal.observability.application_id
    privileges = ["USE_CATALOG"]
  }
}

resource "databricks_grants" "schema_read" {
  for_each = {
    bronze        = databricks_schema.bronze.name
    silver        = databricks_schema.silver.name
    gold          = databricks_schema.gold.name
    observability = databricks_schema.observability.name
  }

  schema = "${databricks_catalog.platform.name}.${each.value}"

  grant {
    principal  = databricks_service_principal.observability.application_id
    privileges = ["USE_SCHEMA", "SELECT"]
  }
}

# The job writes its own results, so it needs MODIFY on the observability
# schema only. Nothing else is writable by this principal.
resource "databricks_grants" "observability_write" {
  schema = "${databricks_catalog.platform.name}.${databricks_schema.observability.name}"

  grant {
    principal  = databricks_service_principal.observability.application_id
    privileges = ["USE_SCHEMA", "SELECT", "MODIFY"]
  }
}

# ---------------------------------------------------------------------------
# Cluster policy: every job cluster must be small, single-user and on a
# fixed runtime, so ad-hoc jobs cannot spin up large ungoverned clusters.
# ---------------------------------------------------------------------------

resource "databricks_cluster_policy" "job_cluster" {
  name = "governed-job-cluster-${var.environment}"

  definition = jsonencode({
    spark_version = {
      type  = "fixed"
      value = "16.4.x-scala2.12"
    }
    node_type_id = {
      type  = "fixed"
      value = "Standard_DS3_v2"
    }
    autoscale = {
      type = "fixed"
      value = {
        min_workers = 1
        max_workers = 4
      }
    }
    data_security_mode = {
      type  = "fixed"
      value = "SINGLE_USER"
    }
    runtime_engine = {
      type  = "fixed"
      value = "STANDARD"
    }
  })
}

# ---------------------------------------------------------------------------
# Scheduled job: runs the observability notebook every morning and writes
# one row per check into platform.observability.check_results.
# ---------------------------------------------------------------------------

resource "databricks_notebook" "observability_checks" {
  path     = "/Shared/platform/${var.environment}/observability_checks"
  language = "PYTHON"
  source   = "${path.module}/files/observability_job.py"
}

resource "databricks_job" "daily_observability" {
  name = "daily-observability-${var.environment}"

  job_cluster {
    job_cluster_key = "observability_cluster"
    new_cluster {
      policy_id = databricks_cluster_policy.job_cluster.id
    }
  }

  task {
    task_key        = "observability_checks"
    job_cluster_key = "observability_cluster"

    notebook_task {
      notebook_path = databricks_notebook.observability_checks.path
      base_parameters = {
        catalog = databricks_catalog.platform.name
        schema  = databricks_schema.gold.name
      }
    }
  }

  schedule {
    quartz_cron_expression = var.job_schedule_cron
    timezone_id            = var.job_schedule_timezone
    pause_status           = "PAUSED" # unpause after the first successful manual run
  }

  tags = {
    owner       = var.owner
    environment = var.environment
    managed_by  = "terraform"
  }
}
