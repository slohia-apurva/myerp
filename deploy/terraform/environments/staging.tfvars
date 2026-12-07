# No domain yet: fallback_tenant serves the Apurvam tenant on the Cloud Run URL.
project_id  = "myerp-staging"
environment = "staging"
# Small shared-CPU database and stopped at night while testing (Sidharth,
# 2026-12-01: November cost ₹5,113, 85% of it the database). Move back to
# db-custom-1-3840 and night stop false when real work starts here.
db_tier                 = "db-g1-small"
db_night_stop           = true
db_high_availability    = false
runtime_service_account = "myerp-runtime@myerp-staging.iam.gserviceaccount.com"
fallback_tenant         = "apurvam"
# Sign in with Google (OAuth client "MyERP staging"; not a secret).
google_client_id = "255819525378-jv4ptq7n0cdr95rpvqtroauk1m57f4rk.apps.googleusercontent.com"
# Read-only service account for Claude sessions to check entries (main.tf).
claude_reader = true
# Admin > Reset data and Trial Data (Sidharth, 2026-11-25). Never on prod.
allow_data_reset = true
# GST portal through Sandbox (#381, GSTIN lookup #397): on, with Sandbox TEST
# keys (key_test_...) in the sandbox-api-key and sandbox-api-secret secrets
# (deploy/terraform/main.tf). Never live keys off prod.
sandbox_gsp = true
# E-invoice and e-way bill through Sandbox: on hold (Sidharth, 2026-12-07);
# the keys give the GSTIN lookup only.
einvoice_api = false
