<!-- Generated: 2026-12-20 | Files scanned: 1070 | Token estimate: ~1000 -->
# Backend (backend/, Django 5.2 + DRF)

## Entry points
config/settings.py (apps, middleware, DATABASES default=platform)   config/urls.py (root routes)
config/wsgi.py (gunicorn)   config/celery.py   manage.py

## Middleware chain
GZip → Security → WhiteNoise → Common → tenancy.TenantMiddleware → Session → CSRF → Auth → audit.AuditMiddleware

## Root routes (config/urls.py)
GET  /api/health/              → tenancy.views.HealthView
GET  /api/group/<slug>/        → tenancy.middleware.choose_group
*    /api/auth/                → accounts.urls (Google sign-in, logout)
*    /api/owner/               → tenancy.urls_owner (Owner Console, outside tenants)
GET  /api/whoami/              → core.views.WhoAmIView
*    /api/v1/                  → each app's urls_v1.py (~610 paths)

## /api/v1 by app (paths; most are companies/<id>/<resource>/...)
core (153)      companies, branches, warehouses, ledgers, ledger-groups, fiscal-years, items, units, item-groups,
                brands, parties, contacts, price-lists, terms, numbering, central/*, exchange/* (import/export),
                print/*, attachments, shares, notifications, gstin-lookup, foreign-lookup, ifsc, report-schedules,
                erpnext-entries/months, party-verification, gst-portal, group-companies
buying (178)    purchase-orders, goods-receipts, purchase-invoices, purchase-returns, debit-notes, direct-bills,
                payments, tds-* (payments, challans, certificates, returns, register, check), bills-of-entry,
                advance-licences, epcg-licences, supplier-complaints, quality-inspections, gstr-2b,
                reports: accounts-payable, pending-purchase-orders, procurement-tracker, purchase-register/mis/dashboard…
selling (153)   sales-orders, pick-lists, scan-picking, delivery-notes, sales-invoices, credit-notes, receipts,
                material-requests, collections, collection-schedule, einvoice-eway-status, gstr-1,
                reports: accounts-receivable, pending-sales-orders, sales-register/mis/dashboard, gross-margin…
stock (40)      stock-transfers, customer-stock, own-use, opening-stock, stock-adjustments, item-setup-check, warehouse-dashboard
manufacturing (44) boms, manufacturing-orders, material-issues, material-returns, production-entries, production-plans, dashboard
posting (20)    postings, connections, trial-balance, balance-sheet, profit-and-loss, ledger-statement,
                stock-summary, stock-ledger, stock-entries, stock-ageing, item-stock, cost-follow, owner-dashboard
shipping (7) shipments, carriers   insurance (3) policies   fixed_assets (4)   audit (1)   accounts (6) users, roles, my-columns

## Pattern
`<app>/urls_v1.py` → `<app>/<feature>.py` (APIView functions; serializer + save fn + checks)
→ models (`<app>/models.py`) → on Submit `posting.service.post(...)`, on Cancel `cancel(...)`
Each entry type also registers: `locks.register` (in-use test), `attachments.register`, connections (posting/connections.py).

## Key files
posting/service.py (post/cancel/post_reversal, on_hand, available, FIFO issue; ~650 lines)
posting/connections.py (linked-docs box, "Open Saved Draft")   posting/books.py, reports.py, financials.py
tenancy/router.py (TenantRouter, PLATFORM_APPS)   tenancy/context.py (use_tenant, tenant_atomic)
tenancy/provisioning.py (create + migrate tenant DBs)   tenancy/tasks.py (tenant_task)
core/exchange.py (Excel import/export registry)   core/locks.py (KEY_FIELDS, refuse_key_changes)
core/duplicates.py (check_name, refuse)   core/numbering.py (number series)   core/printout.py (report PDFs, reportlab)
core/mail.py (SMTP per company Mail Account)   core/paging.py (server paging + column search)

## Management commands
tenancy: create_tenant, migrate_tenants, deploy_migrate, run_scheduled, import_hsn, import_pins
accounts: create_tenant_user

## Size
buying ~50k lines, selling ~37k, core ~28k, posting ~7.9k, stock ~7.4k, manufacturing ~7k, others <2k each.
Tests: backend/tests (214 files; conftest makes tenants alpha, beta).
