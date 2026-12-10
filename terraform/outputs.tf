output "catalog_name" {
  description = "Name of the Unity Catalog catalog created for the lakehouse."
  value       = databricks_catalog.platform.name
}

output "schemas" {
  description = "Schemas created inside the catalog."
  value = {
    bronze        = databricks_schema.bronze.name
    silver        = databricks_schema.silver.name
    gold          = databricks_schema.gold.name
    observability = databricks_schema.observability.name
  }
}

output "cluster_policy_id" {
  description = "ID of the governed job-cluster policy."
  value       = databricks_cluster_policy.job_cluster.id
}

output "observability_job_id" {
  description = "ID of the scheduled daily observability job."
  value       = databricks_job.daily_observability.id
}

output "observability_service_principal_application_id" {
  description = "Application ID of the read-only service principal used by the observability job. Create its secret outside Terraform."
  value       = databricks_service_principal.observability.application_id
}
