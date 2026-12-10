variable "workspace_host" {
  description = "URL of the Databricks workspace, e.g. https://adb-1234567890123456.7.azuredatabricks.net. Leave unset to authenticate via the DATABRICKS_HOST environment variable instead."
  type        = string
  default     = null

  validation {
    condition     = var.workspace_host == null || can(regex("^https://adb-[0-9]+\\.[0-9]+\\.azuredatabricks\\.net$", var.workspace_host))
    error_message = "workspace_host must be a Databricks workspace URL such as https://adb-1234567890123456.7.azuredatabricks.net."
  }
}

variable "environment" {
  description = "Deployment environment. Used in resource names and tags so the same configuration can be applied to dev, staging and prod workspaces."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of dev, staging, prod."
  }
}

variable "catalog_name" {
  description = "Name of the Unity Catalog catalog that holds the medallion layers."
  type        = string
  default     = "platform"
}

variable "owner" {
  description = "Owner recorded on the catalog and job, e.g. the data platform team or individual."
  type        = string
  default     = "data-platform"
}

variable "job_schedule_cron" {
  description = "Quartz cron expression (UTC) for the daily observability job. Default is 06:00 daily."
  type        = string
  default     = "0 0 6 * * ?"
}

variable "job_schedule_timezone" {
  description = "Timezone for the daily observability job schedule."
  type        = string
  default     = "Europe/London"
}
