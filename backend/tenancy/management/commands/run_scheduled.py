import logging

from django.core.management.base import BaseCommand
from django.utils import timezone

from tenancy.context import tenant_atomic, use_tenant
from tenancy.models import Tenant

log = logging.getLogger(__name__)


class Command(BaseCommand):
    help = (
        "Scheduled work, run every hour by Cloud Scheduler (deploy/terraform, job "
        "myerp-scheduled). Each piece checks for itself whether it is due, so a "
        "missed or repeated hour does no harm. Now: the daily Stock Check of each "
        "company that has it on (buying/planning.py), the automatic reminders "
        "to suppliers (buying/auto_reminders.py), the daily shipment tracking "
        "from 7 am (shipping/tracking.py), and the bell for reverse charge bills whose "
        "Self Invoice is getting late (buying/reverse_charge.py), the party "
        "verification mails, reminders and holds (core/party_verification.py), and "
        "the bell for lower TDS certificates nearly used up or about to end "
        "(buying/tds_certificates.py), and the reports mailed on a schedule "
        "(core/report_schedules.py), and the reminders on supplier complaints not "
        "answered by their reply date (buying/complaints.py), and the bell and mail"
        " before an advance licence's import or export date ends (buying/advance_licences.py), "
        "and before an EPCG licence's import date, Block 1 or obligation ends "
        "(buying/epcg_licences.py), and the Collection Agent's mails to customers with "
        "money due (selling/collection_agent.py)."
    )

    def handle(self, *args, **options):
        from buying import (
            advance_licences,
            auto_reminders,
            bills_of_entry,
            complaints,
            epcg_licences,
            form131,
            planning,
            reverse_charge,
            tds_certificates,
            tds_payments,
        )
        from buying.models import ReminderSchedule
        from core import party_verification, report_schedules
        from core.models import Company
        from selling import collection_agent, collection_morning
        from shipping import tracking

        now = timezone.now()
        failed = 0
        for tenant in Tenant.objects.filter(status=Tenant.Status.ACTIVE).order_by("id"):
            with use_tenant(tenant):
                for company in Company.objects.filter(daily_stock_check=True).order_by("id"):
                    if not planning.due(company, now):
                        continue
                    try:
                        with tenant_atomic():
                            runs = planning.daily_run(company, now)
                    except Exception:
                        failed += 1
                        log.exception("Daily Stock Check failed: %s / %s", tenant.slug, company)
                        continue
                    made = sum(r.order_count for r in runs)
                    self.stdout.write(
                        f"{tenant.slug} / {company.name}: {len(runs)} branch(es), {made} draft(s)"
                    )
                for company in Company.objects.order_by("id"):
                    if not tracking.due(company, now):
                        continue
                    try:
                        with tenant_atomic():
                            run = tracking.refresh(company, now)
                    except Exception:
                        failed += 1
                        log.exception("Shipment tracking failed: %s / %s", tenant.slug, company)
                        continue
                    self.stdout.write(
                        f"{tenant.slug} / {company.name}: tracked {run.checked} shipment(s), "
                        f"{run.added} new status(es)"
                    )
                try:
                    with tenant_atomic():
                        late = reverse_charge.remind_late_self_invoices(now)
                except Exception:
                    failed += 1
                    log.exception("Self invoice reminders failed: %s", tenant.slug)
                else:
                    if late:
                        self.stdout.write(f"{tenant.slug}: {late} self invoice reminder(s)")
                try:
                    got = party_verification.run(now)
                except Exception:
                    failed += 1
                    log.exception("Party verification failed: %s", tenant.slug)
                else:
                    if any(got.values()):
                        self.stdout.write(f"{tenant.slug}: party verification {got}")
                try:
                    with tenant_atomic():
                        bonds = bills_of_entry.remind_bond_ending(now)
                except Exception:
                    failed += 1
                    log.exception("Bond period reminders failed: %s", tenant.slug)
                else:
                    if bonds:
                        self.stdout.write(f"{tenant.slug}: {bonds} bond period reminder(s)")
                try:
                    with tenant_atomic():
                        certs = tds_certificates.remind(now)
                except Exception:
                    failed += 1
                    log.exception("TDS certificate reminders failed: %s", tenant.slug)
                else:
                    if certs:
                        self.stdout.write(f"{tenant.slug}: {certs} TDS certificate reminder(s)")
                try:
                    with tenant_atomic():
                        jobs = form131.run_jobs(now)
                except Exception:
                    failed += 1
                    log.exception("Form 131 jobs failed: %s", tenant.slug)
                else:
                    if jobs:
                        self.stdout.write(f"{tenant.slug}: {jobs} Form 131 job(s) done")
                try:
                    with tenant_atomic():
                        due = tds_payments.remind(now)
                except Exception:
                    failed += 1
                    log.exception("TDS payment reminders failed: %s", tenant.slug)
                else:
                    if due:
                        self.stdout.write(f"{tenant.slug}: {due} TDS payment reminder(s)")
                try:
                    with tenant_atomic():
                        licences = advance_licences.remind(now)
                except Exception:
                    failed += 1
                    log.exception("Advance licence reminders failed: %s", tenant.slug)
                else:
                    if licences:
                        self.stdout.write(f"{tenant.slug}: {licences} advance licence reminder(s)")
                try:
                    with tenant_atomic():
                        epcg = epcg_licences.remind(now)
                except Exception:
                    failed += 1
                    log.exception("EPCG licence reminders failed: %s", tenant.slug)
                else:
                    if epcg:
                        self.stdout.write(f"{tenant.slug}: {epcg} EPCG licence reminder(s)")
                try:
                    reminded, unsent = complaints.remind_due(now)
                except Exception:
                    failed += 1
                    log.exception("Supplier complaint reminders failed: %s", tenant.slug)
                else:
                    if reminded or unsent:
                        self.stdout.write(
                            f"{tenant.slug}: {reminded} complaint reminder(s), {unsent} not sent"
                        )
                try:
                    mailed, missed = report_schedules.run_due(now)
                except Exception:
                    failed += 1
                    log.exception("Scheduled report mails failed: %s", tenant.slug)
                else:
                    if mailed or missed:
                        self.stdout.write(
                            f"{tenant.slug}: {mailed} scheduled report(s), {missed} not sent"
                        )
                if collection_agent.check_due(collection_agent.current(), now):
                    try:
                        kept, broken = collection_agent.daily_check(now)
                    except Exception:
                        failed += 1
                        log.exception("Collection promise check failed: %s", tenant.slug)
                    else:
                        if kept or broken:
                            self.stdout.write(
                                f"{tenant.slug}: {kept} promise(s) kept, {broken} broken"
                            )
                if collection_morning.due(collection_agent.current(), now):
                    try:
                        sent, missed = collection_morning.run(now)
                    except Exception:
                        failed += 1
                        log.exception("Collection morning lists failed: %s", tenant.slug)
                    else:
                        self.stdout.write(
                            f"{tenant.slug}: {sent} morning list(s) mailed, {missed} not mailed"
                        )
                if collection_agent.due(collection_agent.current(), now):
                    try:
                        mailed, missed = collection_agent.run(now)
                    except Exception:
                        failed += 1
                        log.exception("Collection mails failed: %s", tenant.slug)
                    else:
                        self.stdout.write(
                            f"{tenant.slug}: {mailed} collection mail(s) sent, {missed} not sent"
                        )
                if auto_reminders.due(ReminderSchedule.current(), now):
                    try:
                        sent, missed = auto_reminders.run(now)
                    except Exception:
                        failed += 1
                        log.exception("Automatic reminders failed: %s", tenant.slug)
                        continue
                    self.stdout.write(f"{tenant.slug}: {sent} reminder(s) sent, {missed} not sent")
        if failed:
            # Logged at ERROR, so the error alerts see it; other companies still ran.
            self.stderr.write(f"{failed} scheduled run(s) failed.")
