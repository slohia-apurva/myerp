# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

# MyERP: notes for Claude sessions

MyERP is Apurvam's own web ERP (books, stock, production, purchase, sales, GST, payroll), built to replace ERPNext and later sold as SaaS. Read `docs/specs/00-architecture-and-roadmap.md` (the plan, design rules 1-18, roadmap) and `docs/decisions/` before changing anything structural.

## Commands

```sh
# Backend (from backend/, venv as below; PLATFORM_DATABASE_URL as in .env.example / CI)
ruff check . && ruff format --check .
python manage.py makemigrations --check --dry-run
pytest tests/test_batches.py                      # one file
pytest tests/test_batches.py::test_name -x        # one test
python manage.py migrate                          # platform database only
python manage.py migrate_tenants                  # every tenant database (deploy runs deploy_migrate = both)
python manage.py create_tenant apurvam "Apurvam group"
python manage.py runserver                        # tenant from Host: apurvam.localhost:8000

# Frontend (from frontend/)
npm ci && npm run dev                             # http://apurvam.localhost:5173, /api proxied keeping Host
npm run build                                     # tsc -b + vite build (the only frontend check)
```

The full pytest suite is slow; run the affected test files locally and let GitHub CI (`.github/workflows/ci.yml`: backend, frontend, terraform, image) run the rest on the pushed branch. Bill Check tests need `tesseract-ocr`.

## Architecture

- **Tenancy.** One platform database (app `tenancy`: tenants, plans, central masters such as HSN, GST rates, PIN codes) plus one database per tenant (a group of companies) for every other app. `TenantMiddleware` picks the tenant from the subdomain; `tenancy.router.TenantRouter` sends each model to the platform alias or the current tenant's alias from `tenancy.context`. Tenant databases are created and migrated by `tenancy/provisioning.py`. Scheduled jobs run hourly through `run_scheduled` (Cloud Scheduler), looping over tenants.
- **Backend apps.** `core` (masters: companies, branches, items, parties, ledgers, units, price lists, plus the shared frameworks `exchange`, `locks`, `duplicates`, `attachments`, `printout`, `paging`, `numbering`, `notifications`, `mail`), `accounts` (users, roles, Google sign-in), `audit`, `buying`, `selling`, `stock`, `manufacturing`, `shipping`, `insurance`, and `posting`. All APIs mount under `/api/v1/` from each app's `urls_v1.py`.
- **Posting.** `posting/service.py` is the only writer of GL entries and stock moves: documents call `post(...)` on Submit and `cancel(...)` on Cancel. It checks open fiscal months, balanced GL, no negative stock (per place and batch, also for later dates), FIFO lots, and takes per-item locks. `posting/connections.py` builds the linked-documents box (and feeds "Open Saved Draft"); `posting/reports.py` and `books.py` read the ledgers.
- **Tests.** `backend/tests/conftest.py` creates two real tenant databases (`alpha`, `beta`) once per session; each test is rolled back. Tests drive the API with Django's client and `HTTP_HOST="alpha.localhost"`; `logged_in("alpha")` gives a signed-in client. An autouse fixture gives items posted without a group the group "General".
- **Frontend.** React 18 + TypeScript + Vite, no router or UI library: `App.tsx` routes on `location.hash` (`#/page/id/sub`), one `.tsx` per screen in `frontend/src/`, shared pieces in `Brand.tsx`, `Master.tsx`, `Combobox.tsx`, `Exchange.tsx`, `Connections.tsx`, `Keep.ts`, API calls in `api.ts`, styles in `app.css`.
- **Deploy.** Merges to main auto-deploy the app to staging on Cloud Run (`deploy-staging.yml`, GCP Mumbai). Production (`myerp-prod`, live books) moves only when an Owner runs *Deploy to production* (`deploy-production.yml`), which promotes the image staging runs after backing up the database; so every migration must be safe on live data. `deploy/terraform` changes need a manual `terraform apply` per environment (`environments/staging.tfvars`, `prod.tfvars`). See `deploy/gcp/README.md`.

## Rules that code must keep

- Two ledgers (GL, stock ledger) are the source of truth; posted entries are immutable (cancel + amend, never edit).
- Money NUMERIC(18,2), qty/rates NUMERIC(18,6). Never floats.
- Tenant isolation: tenant data is reached only inside `tenancy.context.use_tenant(...)` (the middleware does this per request). Never pass `.using(...)` to reach another tenant. Transactions on tenant data use `tenancy.context.tenant_atomic()`, never bare `transaction.atomic` (that opens on the platform database). Platform-side apps are listed in `tenancy.router.PLATFORM_APPS`; everything else is tenant-side.
- No tenant-specific code: differences between tenants are data or plan feature flags.
- Tax rates, TDS sections, payroll rates are dated master data, never constants in code.
- AI only creates drafts or suggestions; a person submits.

## Working

- Backend: `cd backend && python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt`. Needs PostgreSQL 16 with a role that can CREATE DATABASE (tests create and drop `test_myerp_tenant_*`).
- Checks before pushing: `ruff check . && ruff format --check . && python manage.py makemigrations --check --dry-run && pytest`; frontend `npm ci && npm run build`.
- Every posting rule gets a test. Every bug found with real data becomes a test before it is fixed.
- One small, testable slice per pull request.
- The user manual lives in `frontend/src/help/manual.tsx` (Help in the top menu; printable). Every pull request that adds or changes a screen updates its chapter in the same PR, in plain words with the on-screen labels in quotes. A new screen also gets a line in `helpTopicFor` (Help.tsx).
- Screen look (Sidharth, 2026-11-11): every form groups its fields in titled boxes using `Section` (Brand.tsx) or a fieldset with a legend, as on the GST and credit tab. Buttons follow the one family in app.css: solid green for Save and main actions, `link`/`secondary` (grey outline) for the rest, `link danger` (red outline) for Disable/Remove. Do not invent new button or box styles.
- Type scale (Sidharth, 2026-11-11; display set changed 2026-11-13 so forms and reading panels line up): one look for both. Box heading 15px bold deep green, field and fact labels 14px bold green in Title Case, values 14px ink. Do not add other heading sizes or colours. On a computer the whole site is drawn 2pt smaller (Sidharth, 2026-12-21): `zoom: 0.86` on `html` in app.css (phones and prints keep their size), so write sizes as above and never zoom a screen of its own. Use `var(--vh)` / `var(--vw)` instead of bare `vh` / `vw`, and convert screen positions (getBoundingClientRect, the window) to page pixels with `pageZoom()` (Zoom.ts). A form's "* Required" note sits at the right of its first heading, never on a line of its own: pass `required` to that `Section` or `Fold` (Brand.tsx `RequiredNote`).
- Field layout (Sidharth, 2026-12-22, preview mockups/form-layout/5): form fields show their name on the left and the box on the right, in columns that line up across every box of the form: `Fields` / `Field` / `FieldBoxes` / `FieldStack` (Brand.tsx), three columns on a computer, two on a narrow window, name above box on a phone. Long fields `span` 2 or 3 columns, short ones are `short`, `place="right"` keeps a field in the right column; small titled boxes go side by side in `FieldBoxes`, each with `Fields one`. Screens move to it one by one (customer/supplier form first); a screen that is changed moves over in the same PR.
- Pickers (Sidharth, 2026-11-11): every dropdown is a type-to-search `Combobox` (Combobox.tsx), never a plain `<select>`, on all screens present and future. A picker takes only a value that is in its list (Sidharth, 2026-11-12): typed text that matches nothing is dropped, never saved, and the server refuses it too (as for the HSN code).
- Actions menu, print and PDF (Sidharth, 2026-11-11): every list or report screen has the one "Actions ▾" button (`ActionsMenu`, Exchange.tsx) at the right of its PageHeader, holding "Print" and "Download PDF" (a columnar report: title, company or group, date, column headings on every page, numbers right-aligned in Indian style, "Page n of m"). Masters get it from `useExchange` (which adds "Import from Excel…" and "Export to Excel"); other lists from `usePrintMenu({ title, scope })`, which reads the screen's own tables (columns with no heading and buttons are left out; mark anything else `no-print`). The PDF is made by `core/printout.py`. Do not add separate Import/Export/Print buttons.
- Import, export and print (Sidharth, 2026-11-11): every masters screen has the standard "Import", "Export", "Print" actions from `useExchange` (Exchange.tsx), served by `core/exchange.py`. Each master registers once with `exchange.register(Master(...))`, naming the same serializer and save function its screen uses: columns come from the serializer, and imports run the form's own checks. Links to other masters go in as names, and nested lists (parts, units of measure) get a sheet of their own, by themselves. A new master registers in the same PR; a field the framework cannot handle gets a `Codec` or an `exclude`, or registration fails.
- Masters in use (Sidharth, 2026-11-11): once any entry is against a master, its key fields cannot change (names, notes, contacts and Disable stay open). Key fields per master are in `core/locks.py` (`KEY_FIELDS`); every master's save calls `refuse_key_changes`, and each new voucher or stock entry registers its own "in use" test there with `locks.register`.
- No duplicate masters (Sidharth, 2026-11-11): a master never holds two records that mean the same thing. Names compare without capitals or extra spaces (tidied on save by `core/duplicates.py`), within the right scope: the tenant for shared masters (parties, items, units, credit terms, roles, item groups, brands), the company for its own (ledgers and ledger groups share one name list, branches, courier accounts). Registration numbers are unique where they identify one thing (company GSTIN/PAN, party GSTIN, bank account number per company, barcode). Enforce both in the database (a `UniqueConstraint` on `Lower(...)`) and in the master's save function with `duplicates.check_name` / `duplicates.refuse`, which name the existing record and send `existing` so the screen's `ErrorNote` links to it; a new master also adds its kind to `existingHref` (ErrorNote.tsx) and opens a record from `?open=ID` (`useOpenParam`). Imports run the same save function. A migration adding such a constraint first checks existing data and stops with a readable list of clashes.
- Create from a dropdown (Sidharth, 2026-11-11): every `Combobox` that picks a master record gets `create={creatable(kind, page, refresh)}` (Create.tsx), passed only when the person's role may add that master. It offers 'Create "<typed>"' when nothing matches exactly, opens the master's own screen in a NEW BROWSER TAB with `?new=<name>` (so the current form's data is kept), and picks the record once that tab saves. Each master screen therefore opens its Add form from `useNewName()` and calls `announceCreated(kind, record)` after a successful add; its list hook exposes a `refresh` that returns the request.
- Where screens open (Sidharth, 2026-11-25, replaces "every function in a new tab"): open, view, edit, new, duplicate, "Create ▾", links to other entries and report drill-downs open in the SAME tab through `openTab` (Master.tsx); "Close"/"Cancel" call `closeThisTab`, which goes back. Lists and reports keep their page, searches, view and picked row with `useKept` (Keep.ts) instead of `useState`. A new tab only where the person must come back to a half-filled form: "Create …" from a dropdown, "Set ledgers", "Request Addition" (`openNewTab`), and links inside an unsaved form. Prints and PDFs share one print tab; Ctrl+click opens a new tab.
- Field help (Sidharth, 2026-12-22): fixed help text for a field goes in `<Hint>` (Hint.tsx) inside its `<label>`, shown from a green "i" after the field name (hover on a computer, tap on a phone), never as a line under the field. Live notes that change with the data (outstanding, stock, warnings) stay as `<span className="small">` under the field.
- Ticks (Sidharth, 2026-11-12): tick boxes and radio buttons are green, not the browser blue; `app.css` sets `accent-color: var(--green)` for all of them, so do not style them separately.
- Unit names (Sidharth, 2026-11-13): in the masters a unit always reads with its short name in brackets, "Kilogram (Kg)" (`unitLabel` / `labelFor`, Units.tsx), in pickers and in shown values. Entry screens (vouchers, stock entries) and reports show the short name alone ("Kg"). Do not show a bare unit name in a master.
- Entry screen buttons (Sidharth, 2026-11-15): every entry screen (vouchers, orders, stock entries) keeps its page open after "Save" and "Submit" (a submitted entry shows "Submitted as <number> on <date> at <time>"), and has, with its other buttons: "Close" (goes back to the screen it was opened from), "Print ▾" (an `ActionsMenu` with `label="Print"` listing the print layouts plus "Download PDF"; new layouts join that list), and on a submitted entry "Create ▾" (`label="Create" main`) for the documents that follow from it (a PO makes a Purchase Receipt or Purchase Invoice; greyed out until built). Lists of entries offer "Print" beside "Open" for the selected entry.
- Master Save stays (Sidharth, 2026-12-18): on every master form "Save" only saves and keeps the form open ("Saved at …" in the band, a new record continues as its Edit form); "Close" (never "Cancel") goes back to the list. Forms opened with `?form=` end with `closeOrStay(saved, toList)` (Create.tsx); a tab opened by "Create …" from a dropdown still closes on Save. Inline forms keep the saved record open. Repeating lines on a form (units, branches) read as plain rows with "Edit"/"Remove" and one edit box with "Done"/"Cancel".
- Record Saved pop-up (Sidharth, 2026-12-25, preview mockups/record-saved/1): every button whose words start with "Save" or "Submit" shows a green "Record Saved" / "Draft Saved" / "Submitted" pop-up with the record's name or number once the server accepts it (`Saved.tsx`, fed by the "myerp-write" event from `api.ts` and the last press from ErrorNote.tsx). It needs no code per screen: send writes through `api`/`upload` and name the button "Save…" / "Submit…". A refusal shows "Can't save yet" instead. `showSaved(title, detail)` is there for a save that has no such button.
- Open Saved Draft (Sidharth, 2026-11-28): when a draft of the follow-on document already exists for an entry, the button that would start a new one opens that draft instead: a "Create ▾" line reads "Open Saved Draft: <kind>" (`draftOr` with `useSavedDrafts`, Connections.tsx, which read the entry's connections), and "Make …" buttons on lists say "Open Saved Draft". New follow-on documents must appear in the entry's connections (posting/connections.py) so this works.
- Attachments (Sidharth, 2026-11-15): every entry screen has the "Attachments" box (`Attachments` in Attachments.tsx: File, Type, Added By, Added On; drop, choose files or take a photo; PDF, images, Word, Excel up to 10 MB) on its form and its view, and files can still be added after Submit. Each new entry type registers once with `attachments.register(record_type, find)` (core/attachments.py), whose `find` returns the entry and whether this person may change its files.

## Checking staging data (read-only)

When the environment has `MYERP_STAGING_READER_KEY` (set up once, deploy/gcp/README.md step 6), a session can read staging's databases and logs, never change them:

```sh
echo "$MYERP_STAGING_READER_KEY" | base64 -d > /tmp/reader.json && chmod 600 /tmp/reader.json
gcloud auth activate-service-account --key-file=/tmp/reader.json --project=myerp-staging
gcloud sql instances execute-sql myerp-staging --database=myerp_platform \
  --sql="SELECT slug, db_name FROM tenancy_tenant"
gcloud sql instances execute-sql myerp-staging --database=myerp_tenant_apurvam \
  --sql="SELECT number, status FROM buying_purchaseorder ORDER BY id DESC LIMIT 5"
gcloud logging read 'resource.type="cloud_run_revision" AND severity>=ERROR' --limit=20 --freshness=1d
```

The Data API stops a query after 30 seconds and returns at most 10 MB, so keep queries small (use LIMIT). Sign-in sessions are hidden. Never write the key to a file in the repository, print it, or use it for prod.
