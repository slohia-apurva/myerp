<!-- Generated: 2026-12-20 | Files scanned: 1070 | Token estimate: ~650 -->
# MyERP Architecture

Django 5.2 + DRF API and a React 18 single-page app, one Docker image on Cloud Run (GCP Mumbai). Multi-tenant SaaS: one platform DB + one PostgreSQL DB per tenant (group of companies). Plan and rules: `docs/specs/00-architecture-and-roadmap.md`, `docs/decisions/`.

## Request flow
```
browser  <tenant>.host/#/page/id/sub
   │  React SPA (frontend/src, hash routing in App.tsx)
   │  fetch /api/... (api.ts)
   ▼
Cloud Run: gunicorn → Django
   GZip → Security → WhiteNoise (serves SPA) → Common
   → TenantMiddleware (subdomain → tenant DB alias, tenancy.context)
   → Session → CSRF → Auth (users live in tenant DB) → AuditMiddleware
   ▼
config/urls.py → /api/v1/ app urls_v1.py → DRF views
   ▼
TenantRouter: tenancy models → platform DB; everything else → current tenant DB
```

## Service boundaries (backend apps)
```
tenancy   platform DB: tenants, central masters (HSN, GST rates, PIN, ports, TDS sections, carriers), owner console
core      masters + shared frameworks (exchange, locks, duplicates, numbering, printout, mail, attachments, paging)
accounts  users, roles, Google sign-in       audit     change log
buying    PO → GRN → purchase invoice → return/debit note, payments, TDS, licences, BOE
selling   SO → pick list → DN → sales invoice → credit note, receipts, collections, e-invoice
stock     transfers, customer stock, own use, opening stock, adjustments
manufacturing  BOM → MO → issue/return → production entry, production plans
posting   the ONLY writer of GL entries + stock moves; books, reports, connections
shipping  shipments + carrier tracking     insurance  transit policies     fixed_assets  asset register
```

## Posting data flow
```
document Submit ──post(voucher, stock lines, gl lines)──► posting/service.py
   checks: open fiscal month, balanced GL, no negative stock (place+batch, later dates), FIFO lots, item locks
   writes: GLEntry, StockMove, StockLot/StockLotUse   (immutable; Cancel → cancel() reversal)
reports/books.py read the two ledgers (GL, stock ledger = source of truth)
```

## Jobs and deploy
- Cloud Scheduler hourly → `run_scheduled` (loops tenants: reminders, report mails, tracking, stock check).
- Merge to main → `deploy-staging.yml` (build image, `deploy_migrate`, Cloud Run). Prod: manual `deploy-production.yml` promotes staging image after DB backup.
- Infra: `deploy/terraform` (manual `terraform apply` per env tfvars).

## Key rules
Money NUMERIC(18,2), qty/rate NUMERIC(18,6). Tenant data only via `use_tenant` / `tenant_atomic`. Rates are dated master data. AI only drafts.
