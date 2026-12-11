resource "google_service_account" "agent_runtime" {
  account_id   = "${var.service_name}-${var.environment}-sa"
  display_name = "Automated Blog Writer Agent (${var.environment})"
  description  = "Least-privilege runtime identity for the ADK Blog Writer Agent."
}

locals {
  runtime_project_roles = toset([
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/dlp.user",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
  ])
}

resource "google_project_iam_member" "agent_runtime_roles" {
  for_each = local.runtime_project_roles

  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.agent_runtime.email}"
}

resource "google_storage_bucket_iam_member" "artifacts_object_admin" {
  bucket = google_storage_bucket.agent_artifacts.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${google_service_account.agent_runtime.email}"
}

resource "google_bigquery_dataset_iam_member" "analytics_data_editor" {
  count = var.enable_bq_analytics ? 1 : 0

  dataset_id = google_bigquery_dataset.agent_analytics[0].dataset_id
  role       = "roles/bigquery.dataEditor"
  member     = "serviceAccount:${google_service_account.agent_runtime.email}"
}
