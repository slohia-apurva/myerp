# Production: the live books (Sidharth, 2026-12-01: purchase data for two
# companies first). Deploys come only from "Deploy to production"
# (.github/workflows/deploy-production.yml), which copies the image staging runs.
project_id  = "myerp-prod"
environment = "prod"
# Small shared-CPU database, stopped 23:00-06:45 India time, to keep costs
# down while two companies start (Sidharth, 2026-12-01); move to
# db-custom-1-3840 and night stop false as use grows. Nightly backups at 22:00
# IST (14 kept), 7 days of point-in-time recovery, and a backup before every
# deploy (main.tf); a deploy at night stops at that backup, changing nothing.
db_tier                 = "db-g1-small"
db_night_stop           = true
db_high_availability    = false
backup_before_deploy    = true
runtime_service_account = "myerp-runtime@myerp-prod.iam.gserviceaccount.com"
# No domain yet: the Cloud Run address serves the tenant "apurvam" once it
# exists. The deploy does not create it: the software owner creates the tenant
# (Apurva Group of Companies) from the owner screen (Sidharth, 2026-12-01).
fallback_tenant        = "apurvam"
create_fallback_tenant = false
# Sign in with Google (OAuth client "MyERP production"; not a secret). Empty
# until the client is made (deploy/gcp/README.md, "Production").
google_client_id = ""
# Never on the live books.
claude_reader    = false
allow_data_reset = false
# GST portal through Sandbox: off until the live sandbox-api-key and
# sandbox-api-secret secrets exist in this project.
sandbox_gsp = false
