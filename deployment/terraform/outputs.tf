output "cloud_run_service_url" {
  description = "HTTPS endpoint for the deployed Automated Blog Writer Agent."
  value       = google_cloud_run_v2_service.blog_writer_agent.uri
}

output "service_account_email" {
  description = "Least-privilege runtime service account email."
  value       = google_service_account.agent_runtime.email
}

output "artifact_bucket_name" {
  description = "GCS bucket storing versioned blog artifacts and telemetry logs."
  value       = google_storage_bucket.agent_artifacts.name
}

output "artifact_registry_repository" {
  description = "Artifact Registry Docker repository path."
  value       = "${var.region}-docker.pkg.dev/${var.project_id}/${google_artifact_registry_repository.agent_images.repository_id}"
}

output "bigquery_analytics_dataset_id" {
  description = "BigQuery dataset ID for ADK Agent Analytics (if enabled)."
  value       = var.enable_bq_analytics ? google_bigquery_dataset.agent_analytics[0].dataset_id : null
}
