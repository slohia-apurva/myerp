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
# No domain yet: the Cloud Run address serves this tenant. The deploy does not
# create it: the software owner created Apurva Group of Companies, short name
# "apurvagroup", in the Owner Console (2026-12-02).
fallback_tenant        = "apurvagroup"
create_fallback_tenant = false
# Sign in with Google (OAuth client "MyERP production", in Testing with test
# users until a domain exists; not a secret).
google_client_id = "260179427486-udcfiv6e3mql305qhneg351r7ccu0u13.apps.googleusercontent.com"
# Email myerp admins (platform-admins secret) about errors; a "not answering"
# check is added once the night stop is off.
alerts = true
# Never on the live books.
claude_reader    = false
allow_data_reset = false
# GST portal through Sandbox, LIVE keys: create the sandbox-api-key and
# sandbox-api-secret secrets in this project BEFORE terraform apply (see
# main.tf). On its own this turns on the GSTIN lookup only (Sidharth, 2026-12-07).
sandbox_gsp = true
# E-invoice and e-way bill through Sandbox: on hold (Sidharth, 2026-12-07).
einvoice_api = false
