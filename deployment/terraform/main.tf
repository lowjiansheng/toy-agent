locals {
  required_apis = toset([
    "aiplatform.googleapis.com",
    "artifactregistry.googleapis.com",
    "bigquery.googleapis.com",
    "cloudtrace.googleapis.com",
    "dlp.googleapis.com",
    "logging.googleapis.com",
    "monitoring.googleapis.com",
    "run.googleapis.com",
    "storage.googleapis.com",
  ])
}

resource "google_project_service" "enabled_apis" {
  for_each = local.required_apis

  project            = var.project_id
  service            = each.value
  disable_on_destroy = false
}

resource "google_artifact_registry_repository" "agent_images" {
  location      = var.region
  repository_id = var.service_name
  description   = "Container images for the Automated Blog Writer Agent."
  format        = "DOCKER"

  depends_on = [google_project_service.enabled_apis]
}

resource "google_cloud_run_v2_service" "blog_writer_agent" {
  name     = "${var.service_name}-${var.environment}"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  template {
    service_account = google_service_account.agent_runtime.email

    scaling {
      min_instance_count = var.min_instances
      max_instance_count = var.max_instances
    }

    max_instance_request_concurrency = 20
    timeout                          = "300s"

    containers {
      image = var.container_image

      ports {
        container_port = 8080
      }

      resources {
        limits = {
          cpu    = "2"
          memory = "2Gi"
        }
        cpu_idle = true
      }

      env {
        name  = "GOOGLE_GENAI_USE_VERTEXAI"
        value = "TRUE"
      }
      env {
        name  = "GOOGLE_CLOUD_PROJECT"
        value = var.project_id
      }
      env {
        name  = "GOOGLE_CLOUD_LOCATION"
        value = var.region
      }
      env {
        name  = "BLOG_AGENT_MODEL"
        value = var.blog_agent_model
      }
      env {
        name  = "ARTIFACT_SERVICE_URI"
        value = "gs://${google_storage_bucket.agent_artifacts.name}"
      }
      env {
        name  = "LOGS_BUCKET_NAME"
        value = google_storage_bucket.agent_artifacts.name
      }
      env {
        name  = "OTEL_SDK_DISABLED"
        value = "false"
      }
      env {
        name  = "OTEL_SERVICE_NAME"
        value = "${var.service_name}-${var.environment}"
      }
      env {
        name  = "OTEL_TRACES_EXPORTER"
        value = "google_cloud_trace"
      }
      env {
        name  = "OTEL_INSTRUMENTATION_GENAI_CAPTURE_MESSAGE_CONTENT"
        value = "NO_CONTENT"
      }
      env {
        name  = "LOG_FORMAT"
        value = "json"
      }
      env {
        name  = "ENABLE_ADK_WEB"
        value = var.environment == "prod" ? "false" : "true"
      }
      env {
        name  = "DLP_ENABLED"
        value = var.enable_cloud_dlp ? "true" : "false"
      }
      env {
        name  = "DLP_LOCATION"
        value = var.region
      }
      env {
        name  = "DLP_FAIL_CLOSED"
        value = var.environment == "prod" ? "true" : "false"
      }

      dynamic "env" {
        for_each = var.dlp_inspect_template != "" ? [1] : []
        content {
          name  = "DLP_INSPECT_TEMPLATE"
          value = var.dlp_inspect_template
        }
      }

      dynamic "env" {
        for_each = var.dlp_deidentify_template != "" ? [1] : []
        content {
          name  = "DLP_DEIDENTIFY_TEMPLATE"
          value = var.dlp_deidentify_template
        }
      }

      dynamic "env" {
        for_each = var.enable_bq_analytics ? [1] : []
        content {
          name  = "BQ_ANALYTICS_DATASET_ID"
          value = google_bigquery_dataset.agent_analytics[0].dataset_id
        }
      }

      startup_probe {
        http_get {
          path = "/healthz"
          port = 8080
        }
        initial_delay_seconds = 5
        period_seconds        = 10
        failure_threshold     = 3
      }

      liveness_probe {
        http_get {
          path = "/readyz"
          port = 8080
        }
        period_seconds    = 30
        failure_threshold = 3
      }
    }
  }

  depends_on = [
    google_project_service.enabled_apis,
    google_project_iam_member.agent_runtime_roles,
  ]
}
