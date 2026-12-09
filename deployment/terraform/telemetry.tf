resource "google_storage_bucket" "agent_artifacts" {
  name                        = "${var.project_id}-${var.service_name}-${var.environment}-artifacts"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  force_destroy               = var.environment != "prod"

  versioning {
    enabled = true
  }

  lifecycle_rule {
    condition {
      num_newer_versions = 10
    }
    action {
      type = "Delete"
    }
  }

  depends_on = [google_project_service.enabled_apis]
}

resource "google_bigquery_dataset" "agent_analytics" {
  count = var.enable_bq_analytics ? 1 : 0

  dataset_id                 = replace("${var.service_name}_${var.environment}_analytics", "-", "_")
  friendly_name              = "Automated Blog Writer Agent Analytics (${var.environment})"
  location                   = var.region
  delete_contents_on_destroy = var.environment != "prod"

  depends_on = [google_project_service.enabled_apis]
}
