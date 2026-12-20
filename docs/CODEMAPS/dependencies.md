<!-- Generated: 2026-12-20 | Files scanned: 1070 | Token estimate: ~500 -->
# Dependencies

## Backend (backend/requirements.txt, Python 3.13)
Django 5.2, djangorestframework 3.16, psycopg 3 (PostgreSQL 16), dj-database-url, gunicorn, whitenoise,
celery 5.5 + redis (tenant_task helper; scheduled work runs via run_scheduled), cryptography (encrypted tenant creds),
google-auth (Google sign-in), requests, openpyxl + lxml (Excel import/export), reportlab (PDF prints/reports),
Bill Check OCR: zxing-cpp (QR), pypdfium2, pytesseract (+ tesseract-ocr binary), pillow.

## Frontend (frontend/package.json, Node 22)
react 18.3, react-dom 18.3; dev: vite 6, typescript 5.8, @vitejs/plugin-react.

## External services
- Google sign-in (accounts.google.com)                          accounts/google.py
- Sandbox.co.in GSP: GSTIN lookup, e-invoice / e-way bill API, bank account verify   core/sandbox_gstin.py, selling/einvoice_api.py, core/bank_verify.py
- gstinapi.in (GSTIN lookup fallback)                           core/gstinapi.py
- Razorpay IFSC (free bank/branch)                              core/ifsc.py
- Foreign tax registers: EU VIES, HMRC, Brønnøysund, Australian ABR, GLEIF   core/foreign_lookup.py
- SMTP (one Google Workspace mailbox per company Mail Account)  core/mail.py
- Courier tracking connectors per carrier                       shipping/tracking.py

## Google Cloud (deploy/terraform, projects myerp-staging / myerp-prod, asia-south1)
Cloud Run (app), Cloud SQL Postgres (private network), Artifact Registry, Secret Manager (Django key, platform DB URL, secrets key, gstinapi + Sandbox keys, platform-admins),
Cloud Scheduler (hourly run_scheduled; staging DB night stop 23:00–06:45 IST), Cloud Storage bucket `<project>-files`,
Monitoring (uptime check, error alerts), service accounts incl. a read-only reader login (tenancy/reader.py).

## CI/CD (.github/workflows)
ci.yml: backend (ruff, makemigrations --check, pytest), frontend (npm run build), terraform fmt/validate, image smoke test
deploy-staging.yml: on merge to main.   deploy-production.yml: manual, Owner types "deploy".
