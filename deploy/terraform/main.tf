# MyERP infrastructure for one environment (staging or prod).
#
# Run by a project Owner from Cloud Shell, per environment (staging or prod):
#   cd deploy/terraform
#   terraform init -reconfigure -backend-config="bucket=myerp-staging-tfstate"
#   terraform apply -var-file=environments/staging.tfvars
#
# GitHub Actions only swaps the container image on the service and the
# migration job; everything else changes here, through a pull request.

locals {
  name = "myerp-${var.environment}"

  # Non-secret settings for the app (see backend/config/settings.py).
  plain_env = {
    DJANGO_DEBUG                 = "0"
    DJANGO_ALLOWED_HOSTS         = var.allowed_hosts
    MYERP_BASE_DOMAIN            = var.base_domain
    MYERP_FALLBACK_TENANT        = var.fallback_tenant
    MYERP_FALLBACK_TENANT_CREATE = var.create_fallback_tenant ? "1" : "0"
    MYERP_FILES_BUCKET           = google_storage_bucket.files.name
    MYERP_GOOGLE_CLIENT_ID       = var.google_client_id
    # The Owner's "Reset data" tool: off unless an environment turns it on.
    MYERP_ALLOW_DATA_RESET = var.allow_data_reset ? "1" : "0"
    # Each deploy grants this login SELECT on every database (tenancy/reader.py).
    MYERP_READER_DB_USER = local.reader_db_user
    # Making e-invoices and e-way bills through Sandbox; the keys alone give
    # only the GSTIN lookup (Sidharth, 2026-12-07).
    MYERP_EINVOICE_API = var.sandbox_gsp && var.einvoice_api ? "1" : "0"
  }

  # Cloud SQL names a service account's database login by its email without
  # ".gserviceaccount.com". Empty when there is no reader.
  reader_db_user = var.claude_reader ? trimsuffix(google_service_account.claude_reader[0].email, ".gserviceaccount.com") : ""

  # Secrets, read by Cloud Run from Secret Manager at start-up.
  secret_env = merge(local.base_secret_env, local.sandbox_secret_env)

  # The GST portal's GSP (core/gst_portal.py), only once its secrets exist:
  # GSTIN lookup always, e-invoice and e-way bill only with einvoice_api.
  sandbox_secret_env = var.sandbox_gsp ? {
    SANDBOX_API_KEY    = data.google_secret_manager_secret.sandbox_api_key[0].secret_id
    SANDBOX_API_SECRET = data.google_secret_manager_secret.sandbox_api_secret[0].secret_id
  } : {}

  base_secret_env = {
    DJANGO_SECRET_KEY     = google_secret_manager_secret.django_secret_key.secret_id
    PLATFORM_DATABASE_URL = google_secret_manager_secret.platform_database_url.secret_id
    GSTINAPI_KEY          = data.google_secret_manager_secret.gstinapi_key.secret_id
    MYERP_SECRETS_KEY     = google_secret_manager_secret.secrets_key.secret_id
    # Sign-in emails of MyERP platform admins, who alone see the Central menu.
    MYERP_PLATFORM_ADMINS = data.google_secret_manager_secret.platform_admins.secret_id
  }

  # Cloud Run needs an image to create the service; CI replaces it on deploy.
  placeholder_image = "us-docker.pkg.dev/cloudrun/container/hello"
}

# ---------------------------------------------------------------- network

resource "google_compute_network" "vpc" {
  name                    = "myerp-vpc"
  auto_create_subnetworks = false
}

resource "google_compute_subnetwork" "app" {
  name                     = "myerp-app"
  region                   = var.region
  network                  = google_compute_network.vpc.id
  ip_cidr_range            = "10.10.0.0/24"
  private_ip_google_access = true
}

# Private range for Google-managed services (Cloud SQL, later Memorystore).
resource "google_compute_global_address" "private_services" {
  name          = "myerp-private-services"
  purpose       = "VPC_PEERING"
  address_type  = "INTERNAL"
  prefix_length = 20
  network       = google_compute_network.vpc.id
}

resource "google_service_networking_connection" "private_services" {
  network                 = google_compute_network.vpc.id
  service                 = "servicenetworking.googleapis.com"
  reserved_peering_ranges = [google_compute_global_address.private_services.name]
}

# ---------------------------------------------------------------- database

resource "google_sql_database_instance" "main" {
  name                = local.name
  database_version    = "POSTGRES_16"
  region              = var.region
  deletion_protection = true

  depends_on = [google_service_networking_connection.private_services]

  settings {
    tier              = var.db_tier
    edition           = "ENTERPRISE"
    availability_type = var.db_high_availability ? "REGIONAL" : "ZONAL"
    disk_type         = "PD_SSD"
    disk_size         = 10
    disk_autoresize   = true

    # Private IP only: the database is not reachable from the internet.
    ip_configuration {
      ipv4_enabled    = false
      private_network = google_compute_network.vpc.id
      ssl_mode        = "ENCRYPTED_ONLY"
    }

    # Nightly backup, 14 kept, plus 7 days of point-in-time recovery: at
    # 02:00 IST, or 22:00 IST when the database is stopped at night (a stopped
    # database takes no backup).
    backup_configuration {
      enabled                        = true
      start_time                     = var.db_night_stop ? "16:30" : "20:30"
      point_in_time_recovery_enabled = true
      transaction_log_retention_days = 7
      location                       = var.region

      backup_retention_settings {
        retained_backups = 14
      }
    }

    # Sunday 21:00 UTC = Monday 02:30 IST.
    maintenance_window {
      day  = 7
      hour = 21
    }

    insights_config {
      query_insights_enabled = true
    }

    # Read-only checks by the claude-reader service account (below) go through
    # Google's Cloud SQL Data API over HTTPS, as that account's own login: the
    # database stays on its private address, with no public IP.
    data_api_access = var.claude_reader ? "ALLOW_DATA_API" : "DISALLOW_DATA_API"

    dynamic "database_flags" {
      for_each = var.claude_reader ? [1] : []
      content {
        name  = "cloudsql.iam_authentication"
        value = "on"
      }
    }
  }

  # Stopped and started each night by the jobs under "night stop" below; an
  # apply must not start it again.
  lifecycle {
    ignore_changes = [settings[0].activation_policy]
  }
}

resource "random_password" "db" {
  length  = 32
  special = false
}

# Cloud SQL users created this way may CREATE DATABASE, which tenant
# provisioning needs (one database per tenant).
resource "google_sql_user" "app" {
  name     = "myerp"
  instance = google_sql_database_instance.main.name
  password = random_password.db.result
}

# ---------------------------------------------------------------- read-only access
# The claude-reader service account lets Claude sessions check entries and
# reports. Its key is made once by an Owner and kept in the Claude environment
# settings, never in this public repository (deploy/gcp/README.md). It can:
#   - run SQL through the Data API as its own database login, which each deploy
#     grants SELECT only, and no sign-in sessions (tenancy/reader.py);
#   - see the database instance's settings and read the logs.
# It cannot change data, read secrets or files, or deploy.

resource "google_service_account" "claude_reader" {
  count        = var.claude_reader ? 1 : 0
  account_id   = "claude-reader"
  display_name = "Claude read-only (checks entries; never changes data)"
}

resource "google_project_iam_member" "claude_reader" {
  for_each = var.claude_reader ? toset([
    "roles/cloudsql.instanceUser", # sign in to the database and run SQL by the Data API
    "roles/cloudsql.viewer",       # see the instance and its databases
    "roles/logging.viewer",        # read the app's logs, to look into errors
  ]) : toset([])
  project = var.project_id
  role    = each.value
  member  = "serviceAccount:${google_service_account.claude_reader[0].email}"
}

resource "google_sql_user" "claude_reader" {
  count    = var.claude_reader ? 1 : 0
  name     = local.reader_db_user
  instance = google_sql_database_instance.main.name
  type     = "CLOUD_IAM_SERVICE_ACCOUNT"
}

# ---------------------------------------------------------------- backup before deploy
# The production deploy backs the database up before it migrates, so a bad
# migration can be undone from that exact point. The deployer (made by
# deploy/gcp/bootstrap.sh) gets only these permissions on the database: it can
# take and see backups, never restore one, change settings or read data.

resource "google_project_iam_custom_role" "backup_maker" {
  count       = var.backup_before_deploy ? 1 : 0
  role_id     = "myerpBackupMaker"
  title       = "MyERP backup before deploy"
  description = "Take and list on-demand Cloud SQL backups; nothing else."
  permissions = [
    "cloudsql.backupRuns.create",
    "cloudsql.backupRuns.get",
    "cloudsql.backupRuns.list",
    "cloudsql.instances.get",
  ]
}

resource "google_project_iam_member" "deployer_backups" {
  count   = var.backup_before_deploy ? 1 : 0
  project = var.project_id
  role    = google_project_iam_custom_role.backup_maker[0].id
  member  = "serviceAccount:myerp-deployer@${var.project_id}.iam.gserviceaccount.com"
}

resource "google_sql_database" "platform" {
  name     = "myerp_platform"
  instance = google_sql_database_instance.main.name
}

# ---------------------------------------------------------------- secrets
# Values also sit in the Terraform state bucket, which only Owners can read.

resource "random_password" "django_secret_key" {
  length  = 50
  special = false
}

resource "google_secret_manager_secret" "django_secret_key" {
  secret_id = "django-secret-key"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "django_secret_key" {
  secret      = google_secret_manager_secret.django_secret_key.id
  secret_data = random_password.django_secret_key.result
}

# The key that locks customers' API secrets (core/secrets.py): a Fernet key,
# which is 32 random bytes as URL-safe base64 with its "=" padding. It must
# never change once secrets are saved with it: a new key cannot read them.
resource "random_id" "secrets_key" {
  byte_length = 32
}

resource "google_secret_manager_secret" "secrets_key" {
  secret_id = "secrets-key"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "secrets_key" {
  secret      = google_secret_manager_secret.secrets_key.id
  secret_data = "${random_id.secrets_key.b64_url}="
}

# The gstinapi.in key is created by hand in the console (never in code or
# state); Terraform only points Cloud Run at it and must not read its value.
data "google_secret_manager_secret" "gstinapi_key" {
  secret_id = "gstinapi-key"
}

# Sandbox (sandbox.co.in) API key and secret for the e-invoice and e-way bill
# portals, also kept by hand. Create both once per project, then apply with
# sandbox_gsp = true (a key starting "key_test" is sent to Sandbox's test server):
#   printf '%s' 'key_live_...' | gcloud secrets create sandbox-api-key \
#     --replication-policy=user-managed --locations=asia-south1 --data-file=-
#   printf '%s' 'secret_live_...' | gcloud secrets create sandbox-api-secret \
#     --replication-policy=user-managed --locations=asia-south1 --data-file=-
data "google_secret_manager_secret" "sandbox_api_key" {
  count     = var.sandbox_gsp ? 1 : 0
  secret_id = "sandbox-api-key"
}

data "google_secret_manager_secret" "sandbox_api_secret" {
  count     = var.sandbox_gsp ? 1 : 0
  secret_id = "sandbox-api-secret"
}

# The platform admins' sign-in emails (comma separated), also kept by hand in
# Secret Manager: the repository is public, so the emails cannot sit in a
# tfvars file, and a Terraform variable left empty on an apply wiped the
# Central menu (16 Nov 2026). Create it once per project, before applying:
#   printf '%s' 'you@example.com' | gcloud secrets create platform-admins \
#     --replication-policy=user-managed --locations=asia-south1 --data-file=-
# and change it later with `gcloud secrets versions add platform-admins`
# followed by a new Cloud Run revision.
data "google_secret_manager_secret" "platform_admins" {
  secret_id = "platform-admins"
}

resource "google_secret_manager_secret" "platform_database_url" {
  secret_id = "platform-database-url"
  replication {
    user_managed {
      replicas {
        location = var.region
      }
    }
  }
}

resource "google_secret_manager_secret_version" "platform_database_url" {
  secret = google_secret_manager_secret.platform_database_url.id
  secret_data = format(
    "postgres://%s:%s@%s:5432/%s",
    google_sql_user.app.name,
    random_password.db.result,
    google_sql_database_instance.main.private_ip_address,
    google_sql_database.platform.name,
  )
}

# ---------------------------------------------------------------- storage

resource "google_artifact_registry_repository" "images" {
  location      = var.region
  repository_id = "myerp"
  format        = "DOCKER"
  description   = "MyERP container images"
}

resource "google_storage_bucket" "files" {
  name                        = "${var.project_id}-files"
  location                    = var.region
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"

  versioning {
    enabled = true
  }
}

resource "google_storage_bucket_iam_member" "runtime_files" {
  bucket = google_storage_bucket.files.name
  role   = "roles/storage.objectAdmin"
  member = "serviceAccount:${var.runtime_service_account}"
}

# ---------------------------------------------------------------- app

resource "google_cloud_run_v2_service" "app" {
  name     = "myerp-app"
  location = var.region
  ingress  = "INGRESS_TRAFFIC_ALL"

  # The app does its own login; no Google sign-in in front of it. This also
  # avoids granting allUsers, which the organisation's policy may forbid.
  invoker_iam_disabled = true

  template {
    service_account = var.runtime_service_account

    scaling {
      min_instance_count = 0
      max_instance_count = 3
    }

    vpc_access {
      network_interfaces {
        network    = google_compute_network.vpc.id
        subnetwork = google_compute_subnetwork.app.id
      }
      egress = "PRIVATE_RANGES_ONLY"
    }

    containers {
      image = local.placeholder_image

      ports {
        container_port = 8000
      }

      resources {
        limits = {
          cpu    = "1"
          memory = "1Gi"
        }

        cpu_idle = true

        # Full CPU while the instance starts, so Django is imported quickly: a
        # person who wakes a sleeping instance waited 6.5 seconds on the median
        # (198 instance starts in the week to 2026-11-25). Charged only for the
        # startup, not while the instance runs.
        startup_cpu_boost = true
      }

      dynamic "env" {
        for_each = local.plain_env
        content {
          name  = env.key
          value = env.value
        }
      }

      dynamic "env" {
        for_each = local.secret_env
        content {
          name = env.key
          value_source {
            secret_key_ref {
              secret  = env.value
              version = "latest"
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      template[0].containers[0].image,
      client,
      client_version,
    ]
  }

  depends_on = [
    google_secret_manager_secret_version.django_secret_key,
    google_secret_manager_secret_version.platform_database_url,
    google_secret_manager_secret_version.secrets_key,
  ]
}

# Runs platform and tenant migrations; CI executes it before each rollout.
resource "google_cloud_run_v2_job" "migrate" {
  name     = "myerp-migrate"
  location = var.region

  template {
    task_count = 1

    template {
      service_account = var.runtime_service_account
      max_retries     = 0
      timeout         = "900s"

      vpc_access {
        network_interfaces {
          network    = google_compute_network.vpc.id
          subnetwork = google_compute_subnetwork.app.id
        }
        egress = "PRIVATE_RANGES_ONLY"
      }

      containers {
        image = local.placeholder_image

        # Admin commands reuse this job by overriding the arguments, e.g.
        #   gcloud run jobs execute myerp-migrate --args=manage.py,create_tenant_user,apurvam,NAME
        command = ["python"]
        args    = ["manage.py", "deploy_migrate"]

        dynamic "env" {
          for_each = local.plain_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value
                version = "latest"
              }
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      template[0].template[0].containers[0].image,
      client,
      client_version,
    ]
  }

  depends_on = [
    google_secret_manager_secret_version.django_secret_key,
    google_secret_manager_secret_version.platform_database_url,
    google_secret_manager_secret_version.secrets_key,
  ]
}

# ---------------------------------------------------------------- scheduled work

# Scheduled work (manage.py run_scheduled), started every hour by Cloud
# Scheduler below; each piece decides for itself whether it is due. Now: the
# daily Stock Check. CI swaps its image on each deploy, as for the migrations.
resource "google_cloud_run_v2_job" "scheduled" {
  name     = "myerp-scheduled"
  location = var.region

  template {
    task_count = 1

    template {
      service_account = var.runtime_service_account
      max_retries     = 0
      timeout         = "600s"

      vpc_access {
        network_interfaces {
          network    = google_compute_network.vpc.id
          subnetwork = google_compute_subnetwork.app.id
        }
        egress = "PRIVATE_RANGES_ONLY"
      }

      containers {
        image = local.placeholder_image

        command = ["python"]
        args    = ["manage.py", "run_scheduled"]

        dynamic "env" {
          for_each = local.plain_env
          content {
            name  = env.key
            value = env.value
          }
        }

        dynamic "env" {
          for_each = local.secret_env
          content {
            name = env.key
            value_source {
              secret_key_ref {
                secret  = env.value
                version = "latest"
              }
            }
          }
        }
      }
    }
  }

  lifecycle {
    ignore_changes = [
      template[0].template[0].containers[0].image,
      client,
      client_version,
    ]
  }

  depends_on = [
    google_secret_manager_secret_version.django_secret_key,
    google_secret_manager_secret_version.platform_database_url,
    google_secret_manager_secret_version.secrets_key,
  ]
}

resource "google_project_service" "scheduler" {
  service            = "cloudscheduler.googleapis.com"
  disable_on_destroy = false
}

# Cloud Scheduler signs in as this account, which may only start the job above.
resource "google_service_account" "scheduler" {
  account_id   = "myerp-scheduler"
  display_name = "MyERP hourly scheduler"
}

resource "google_cloud_run_v2_job_iam_member" "scheduler_runs_job" {
  name     = google_cloud_run_v2_job.scheduled.name
  location = var.region
  role     = "roles/run.invoker"
  member   = "serviceAccount:${google_service_account.scheduler.email}"
}

resource "google_cloud_scheduler_job" "hourly" {
  name   = "myerp-hourly"
  region = var.region
  # Only while the database is up when it stops at night (see below).
  schedule  = var.db_night_stop ? "0 7-22 * * *" : "0 * * * *"
  time_zone = "Asia/Kolkata"

  http_target {
    http_method = "POST"
    uri         = "https://run.googleapis.com/v2/${google_cloud_run_v2_job.scheduled.id}:run"

    oauth_token {
      service_account_email = google_service_account.scheduler.email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }

  depends_on = [
    google_project_service.scheduler,
    google_cloud_run_v2_job_iam_member.scheduler_runs_job,
  ]
}

# ---------------------------------------------------------------- night stop

# Staging while testing (Sidharth, 2026-12-01): the database is stopped from
# 23:00 to 06:45 India time to save about a third of its cost. The app and the
# hourly work do nothing while it is stopped. Cloud SQL has no per-instance
# roles, so this account gets cloudsql.editor on the project; only the two
# jobs below sign in as it.
resource "google_service_account" "db_night" {
  count        = var.db_night_stop ? 1 : 0
  account_id   = "myerp-db-night"
  display_name = "MyERP database night stop"
}

resource "google_project_iam_member" "db_night" {
  count   = var.db_night_stop ? 1 : 0
  project = var.project_id
  role    = "roles/cloudsql.editor"
  member  = "serviceAccount:${google_service_account.db_night[0].email}"
}

locals {
  db_night_jobs = var.db_night_stop ? {
    stop  = { schedule = "0 23 * * *", policy = "NEVER" }
    start = { schedule = "45 6 * * *", policy = "ALWAYS" }
  } : {}
}

resource "google_cloud_scheduler_job" "db_night" {
  for_each  = local.db_night_jobs
  name      = "myerp-db-${each.key}"
  region    = var.region
  schedule  = each.value.schedule
  time_zone = "Asia/Kolkata"

  http_target {
    http_method = "PATCH"
    uri         = "https://sqladmin.googleapis.com/v1/projects/${var.project_id}/instances/${google_sql_database_instance.main.name}"
    body        = base64encode(jsonencode({ settings = { activationPolicy = each.value.policy } }))
    headers     = { "Content-Type" = "application/json" }

    oauth_token {
      service_account_email = google_service_account.db_night[0].email
      scope                 = "https://www.googleapis.com/auth/cloud-platform"
    }
  }

  depends_on = [
    google_project_service.scheduler,
    google_project_iam_member.db_night,
  ]
}

# ---------------------------------------------------------------- alerts

# Email the platform admins (the hand-kept platform-admins secret, so no email
# address sits in this public repository) when the app or a job logs an error,
# and, while the database runs all night, when the app stops answering. Prod
# only (alerts = true). Terraform reads the secret's value into its state,
# which only Owners can read, like the database password.
data "google_secret_manager_secret_version" "platform_admins" {
  count  = var.alerts ? 1 : 0
  secret = data.google_secret_manager_secret.platform_admins.id
}

locals {
  # The addresses are kept out of this public repository, not secret from
  # Terraform: nonsensitive() lets them name the email channels (for_each
  # refuses sensitive values).
  alert_emails = var.alerts ? toset([
    for e in split(",", nonsensitive(data.google_secret_manager_secret_version.platform_admins[0].secret_data)) :
    lower(trimspace(e)) if trimspace(e) != ""
  ]) : toset([])
  # A night-stopped database fails every check from 23:00 to 06:45.
  uptime_check = var.alerts && !var.db_night_stop
}

resource "google_monitoring_notification_channel" "admin_email" {
  for_each     = local.alert_emails
  display_name = "MyERP admin ${each.value}"
  type         = "email"
  labels = {
    email_address = each.value
  }
}

# Any ERROR from the app (failed requests, crashes) or from the migration and
# hourly jobs. At most one email an hour while errors go on.
resource "google_monitoring_alert_policy" "errors" {
  count        = var.alerts ? 1 : 0
  display_name = "MyERP ${var.environment}: errors"
  combiner     = "OR"

  conditions {
    display_name = "An error in the app or a job"
    condition_matched_log {
      filter = "severity>=ERROR AND (resource.type=\"cloud_run_revision\" AND resource.labels.service_name=\"myerp-app\" OR resource.type=\"cloud_run_job\")"
    }
  }

  alert_strategy {
    notification_rate_limit {
      period = "3600s"
    }
    auto_close = "1800s"
  }

  documentation {
    content   = "MyERP ${var.environment} logged an error. Open Logging > Logs Explorer in ${var.project_id} with severity Error to see it, or ask Claude in the MyERP project."
    mime_type = "text/markdown"
  }

  notification_channels = [for c in google_monitoring_notification_channel.admin_email : c.id]
}

# The app answers /api/health/ (which also reaches the database) every 5
# minutes from three places; alert when it fails for 10 minutes.
resource "google_monitoring_uptime_check_config" "health" {
  count        = local.uptime_check ? 1 : 0
  display_name = "MyERP ${var.environment} health"
  timeout      = "10s"
  period       = "300s"

  http_check {
    path         = "/api/health/"
    port         = 443
    use_ssl      = true
    validate_ssl = true
  }

  monitored_resource {
    type = "uptime_url"
    labels = {
      project_id = var.project_id
      host       = trimprefix(google_cloud_run_v2_service.app.uri, "https://")
    }
  }

  selected_regions = ["ASIA_PACIFIC", "EUROPE", "USA_VIRGINIA"]
}

resource "google_monitoring_alert_policy" "down" {
  count        = local.uptime_check ? 1 : 0
  display_name = "MyERP ${var.environment}: not answering"
  combiner     = "OR"

  conditions {
    display_name = "Health check failing"
    condition_threshold {
      filter          = "metric.type=\"monitoring.googleapis.com/uptime_check/check_passed\" AND resource.type=\"uptime_url\" AND metric.label.check_id=\"${google_monitoring_uptime_check_config.health[0].uptime_check_id}\""
      duration        = "600s"
      comparison      = "COMPARISON_GT"
      threshold_value = 1

      aggregations {
        alignment_period     = "300s"
        per_series_aligner   = "ALIGN_NEXT_OLDER"
        cross_series_reducer = "REDUCE_COUNT_FALSE"
        group_by_fields      = ["resource.label.host"]
      }
    }
  }

  documentation {
    content   = "MyERP ${var.environment} has not answered its health check for 10 minutes."
    mime_type = "text/markdown"
  }

  notification_channels = [for c in google_monitoring_notification_channel.admin_email : c.id]
}
