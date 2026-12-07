variable "project_id" {
  description = "Google Cloud project, e.g. myerp-staging"
  type        = string
}

variable "environment" {
  description = "staging or prod"
  type        = string
  validation {
    condition     = contains(["staging", "prod"], var.environment)
    error_message = "environment must be staging or prod."
  }
}

variable "region" {
  description = "Mumbai keeps all data in India"
  type        = string
  default     = "asia-south1"
}

variable "db_tier" {
  description = "Cloud SQL machine type"
  type        = string
  default     = "db-custom-1-3840"
}

variable "db_night_stop" {
  description = "Stop the database from 23:00 to 06:45 India time (saves about a third of its cost; nothing works meanwhile). For staging while testing; keep false for live books."
  type        = bool
  default     = false
}

variable "db_high_availability" {
  description = "Standby in a second zone (prod only; doubles the database cost)"
  type        = bool
  default     = false
}

variable "allowed_hosts" {
  description = "Host names Django accepts, comma separated (the Cloud Run URL until a domain is set)"
  type        = string
  default     = ".run.app"
}

variable "base_domain" {
  description = "Tenants are reached at <tenant>.<base_domain>; a placeholder until the domain is registered"
  type        = string
  default     = "myerp.invalid"
}

variable "runtime_service_account" {
  description = "Created by deploy/gcp/bootstrap.sh"
  type        = string
}

variable "fallback_tenant" {
  description = "Tenant served on hosts with no tenant subdomain, until a domain is set (staging and, for now, prod). Empty once tenants have subdomains."
  type        = string
  default     = ""
}

variable "create_fallback_tenant" {
  description = "Let the deploy create the fallback tenant when it is missing. Off in prod, where the software owner creates every tenant."
  type        = bool
  default     = true
}

variable "google_client_id" {
  description = "OAuth client id for Sign in with Google (APIs & Services > Credentials). Not a secret. Empty until created; sign-in then says it is not set up."
  type        = string
  default     = ""
}

variable "allow_data_reset" {
  description = "Let an Owner use Admin > Reset data. For staging and trial runs; keep false for live books."
  type        = bool
  default     = false
}

variable "claude_reader" {
  description = "Create the claude-reader service account, which may read the database (never change it) and the logs, so Claude sessions can check entries. Staging only; keep false where live books are kept."
  type        = bool
  default     = false
}

variable "sandbox_gsp" {
  description = "Pass the Sandbox (GST portal GSP) API key and secret to the app, which turns on the Sandbox GSTIN lookup (party name and every address). Turn on only after creating the sandbox-api-key and sandbox-api-secret secrets by hand; while off, the lookup uses gstinapi.in. E-invoice and e-way bill need einvoice_api as well."
  type        = bool
  default     = false
}

variable "einvoice_api" {
  description = "Let the app make e-invoices and e-way bills through Sandbox (needs sandbox_gsp). While off, those buttons stay hidden and the JSON download is used; the GSTIN lookup is not affected."
  type        = bool
  default     = false
}

variable "backup_before_deploy" {
  description = "Let the GitHub deployer take an on-demand database backup (and nothing else on the database), which the production deploy does before migrating. Prod only."
  type        = bool
  default     = false
}

variable "alerts" {
  description = "Email the platform admins (the platform-admins secret) about errors and, without the night stop, downtime. Prod."
  type        = bool
  default     = false
}
