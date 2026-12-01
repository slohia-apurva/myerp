# Production: the live books (Sidharth, 2026-12-01: purchase data for two
# companies first). Deploys come only from "Deploy to production"
# (.github/workflows/deploy-production.yml), which copies the image staging runs.
project_id  = "myerp-prod"
environment = "prod"
# Dedicated CPU, never stopped at night. Nightly backups (14 kept), 7 days of
# point-in-time recovery, and a backup before every deploy (main.tf).
db_tier                 = "db-custom-1-3840"
db_night_stop           = false
db_high_availability    = false
backup_before_deploy    = true
runtime_service_account = "myerp-runtime@myerp-prod.iam.gserviceaccount.com"
# No domain yet: serve the Apurvam tenant on the Cloud Run address, as staging
# does. Empty this once tenants are reached at <tenant>.<domain>.
fallback_tenant = "apurvam"
# Sign in with Google (OAuth client "MyERP production"; not a secret). Empty
# until the client is made (deploy/gcp/README.md, "Production").
google_client_id = ""
# Never on the live books.
claude_reader    = false
allow_data_reset = false
# GST portal through Sandbox: off until the live sandbox-api-key and
# sandbox-api-secret secrets exist in this project.
sandbox_gsp = false
