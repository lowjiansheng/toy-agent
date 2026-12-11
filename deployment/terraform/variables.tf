variable "project_id" {
  description = "GCP project ID hosting the Automated Blog Writer Agent."
  type        = string
}

variable "region" {
  description = "GCP region for Cloud Run, Artifact Registry, and GCS."
  type        = string
  default     = "us-central1"
}

variable "environment" {
  description = "Deployment environment label (e.g., staging, prod)."
  type        = string
  default     = "staging"
}

variable "service_name" {
  description = "Cloud Run service name."
  type        = string
  default     = "automated-blog-writer-agent"
}

variable "container_image" {
  description = "Immutable container image URI (preferably digest or SHA-tagged)."
  type        = string
}

variable "blog_agent_model" {
  description = "Primary Gemini model used by the writing agents."
  type        = string
  default     = "gemini-2.5-flash"
}

variable "min_instances" {
  description = "Minimum Cloud Run instances (0 enables scale-to-zero)."
  type        = number
  default     = 0
}

variable "max_instances" {
  description = "Maximum Cloud Run instances for burst scaling."
  type        = number
  default     = 5
}

variable "enable_bq_analytics" {
  description = "Provision BigQuery dataset and enable ADK BigQueryAgentAnalyticsPlugin."
  type        = bool
  default     = true
}

variable "enable_cloud_dlp" {
  description = "Enable Google Cloud DLP (Sensitive Data Protection) for PII & secret scrubbing."
  type        = bool
  default     = true
}

variable "dlp_inspect_template" {
  description = "Optional Cloud DLP inspect template resource name."
  type        = string
  default     = ""
}

variable "dlp_deidentify_template" {
  description = "Optional Cloud DLP de-identify template resource name."
  type        = string
  default     = ""
}
