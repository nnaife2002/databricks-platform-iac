terraform {
  required_version = ">= 1.9.0, < 2.0.0"

  required_providers {
    databricks = {
      source  = "databricks/databricks"
      version = "~> 1.147.0"
    }
  }

  # No backend is configured on purpose: this repository validates the
  # configuration in CI but never applies it automatically. Point it at a
  # backend (e.g. azurerm) before running `terraform apply` against a real
  # workspace. See README.md.
}

provider "databricks" {
  # Authentication is intentionally left to environment variables:
  #   DATABRICKS_HOST  - workspace URL, e.g. https://adb-1234567890123456.7.azuredatabricks.net
  #   DATABRICKS_TOKEN - personal access token, or use Azure CLI / service
  #                      principal auth (DATABRICKS_CLIENT_ID / SECRET).
  # No credentials are stored in this repository.
  host = var.workspace_host
}
