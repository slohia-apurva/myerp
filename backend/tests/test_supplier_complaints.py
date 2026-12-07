# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Supplier complaints against purchase bills (Sidharth, 2026-12-06, previews
mockups/supplier-complaints/1-3): the lines with a problem, mailed to the
supplier, replies, and how it was settled. Nothing is posted."""

from datetime import timedelta

import pytest
from django.core import mail as outbox

from core import secrets
from core.models import Ledger, MailAccount, PartyContact
from posting.models import GLEntry
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401
from tests.test_purchase_returns import _bill

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture(autouse=True)
def _secrets_key(settings):
    from cryptography.fernet import Fernet

    settings.MYERP_SECRETS_KEY = Fernet.generate_key().decode()


@pytest.fixture
def billed(received, buyer, alpha):
    inv = _bill(buyer, received)
    with use_tenant(alpha):
        party = Ledger.objects.get(pk=received["local"]).party_id
        PartyContact.objects.create(party_id=party, name="Anil Gurung", email="sales@dtt.in")
    return {**received, "invoice": inv["id"], "invoice_number": inv["number"]}


def _url(g):
    return f"companies/{g['company']}/supplier-complaints/"


def _draft(client, g, **more):
    made = call(client, "get", f"{_url(g)}draft-from/?invoice={g['invoice']}").json()
    tea = next(ln for ln in made["bill_lines"] if ln["item_name"] != "Tea Box")
    body = {
        "invoice": g["invoice"],
        "complaint_date": TODAY.isoformat(),
        "complaint_type": "  moisture /  Musty smell ",
        "priority": "high",
        "action_wanted": "replacement",
        "description": "Moisture 9.2% against 7% max in 10 bags.",
        "lines": [
            {
                "invoice_line": tea["invoice_line"],
                "batch": tea["batches"][0]["id"] if tea["batches"] else None,
                "qty": "100",
                "problem": "Musty smell",
            }
        ],
        **more,
    }
    done = call(client, "post", _url(g), body)
    assert done.status_code == 201, done.json()
    return done.json(), tea


def test_a_complaint_lists_the_bills_lines_and_values_them_at_the_bill_rate(buyer, billed):
    made = call(buyer, "get", f"{_url(billed)}draft-from/?receipt={billed['receipt']}").json()
    assert made["invoice"] == billed["invoice"]
    assert made["receipts"][0]["number"] == billed["receipt_number"]
    c, tea = _draft(buyer, billed)
    assert c["status"] == "draft" and c["number"] == ""
    assert c["complaint_type"] == "moisture / Musty smell"  # spaces tidied
    line = c["lines"][0]
    assert line["qty"] == "100" and line["batch_number"]
    assert c["value_affected"] == f"{100 * float(tea['rate']):.2f}"
    assert c["supplier_name"] and c["bill_no"] == "DTT/1201"


def test_more_than_billed_is_refused(buyer, billed):
    made = call(buyer, "get", f"{_url(billed)}draft-from/?invoice={billed['invoice']}").json()
    tea = made["bill_lines"][0]
    body = {
        "invoice": billed["invoice"],
        "complaint_date": TODAY.isoformat(),
        "complaint_type": "Short Supply",
        "action_wanted": "debit_note",
        "description": "Short.",
        "lines": [{"invoice_line": tea["invoice_line"], "qty": "999999"}],
    }
    done = call(buyer, "post", _url(billed), body)
    assert done.status_code == 400
    assert "only" in done.json()["lines"][0]


def test_types_typed_before_are_offered_and_reused_whatever_the_capitals(buyer, billed):
    first, _ = _draft(buyer, billed)
    second, _ = _draft(buyer, billed, complaint_type="MOISTURE / MUSTY SMELL")
    assert second["complaint_type"] == first["complaint_type"]
    types = call(buyer, "get", f"{_url(billed)}types/").json()
    assert types == ["moisture / Musty smell"]


def test_sending_numbers_it_mails_the_supplier_and_posts_nothing(buyer, billed, alpha):
    c, _ = _draft(buyer, billed)
    with use_tenant(alpha):
        MailAccount.objects.create(
            company_id=billed["company"], address="purchase@x.in", from_name="Purchase",
            password=secrets.lock("app-password"),
        )  # fmt: skip
        before = GLEntry.objects.count()
    link = f"supplier-complaints/{c['id']}/mail/"
    draft = call(buyer, "get", link).json()
    assert draft["to"] == [{"name": "Anil Gurung", "email": "sales@dtt.in"}]
    assert "DTT/1201" in draft["subject"]
    body = {"to": ["sales@dtt.in"], "cc": [], "subject": draft["subject"],
            "message": draft["message"]}  # fmt: skip
    done = call(buyer, "post", link, body)
    assert done.status_code == 200, done.json()
    sent = done.json()
    assert sent["status"] == "sent" and sent["number"]
    assert sent["events"][0]["kind"] == "sent"
    m = outbox.outbox[-1]
    assert sent["number"] in m.subject and m.to == ["sales@dtt.in"]
    assert m.attachments[0][0].endswith(".pdf")
    with use_tenant(alpha):
        assert GLEntry.objects.count() == before
    # Fixed once sent.
    again = call(buyer, "patch", f"supplier-complaints/{c['id']}/", {})
    assert again.status_code == 400


def test_reply_then_resolve_then_reopen(buyer, owner, billed):
    c, _ = _draft(buyer, billed)
    link = f"supplier-complaints/{c['id']}/"
    assert call(buyer, "post", f"{link}reply/", {"text": "x"}).status_code == 400  # not sent
    done = call(owner, "post", f"{link}mark-sent/", {"note": "Phoned Mr Gurung"})
    assert done.status_code == 200, done.json()
    assert done.json()["status"] == "sent" and done.json()["number"]
    done = call(buyer, "post", f"{link}reply/", {"text": "Will replace", "who": "Anil"})
    assert done.json()["status"] == "replied"
    done = call(owner, "post", f"{link}resolve/", {"outcome": "replaced",
                                                   "amount_recovered": "1500"})  # fmt: skip
    assert done.status_code == 200, done.json()
    assert done.json()["status"] == "resolved" and done.json()["amount_recovered"] == "1500.00"
    done = call(owner, "post", f"{link}reopen/", {})
    assert done.json()["status"] == "replied" and done.json()["outcome"] == ""
    done = call(owner, "post", f"{link}resolve/", {"outcome": "rejected",
                                                   "amount_recovered": "99"})  # fmt: skip
    assert done.json()["status"] == "closed" and done.json()["amount_recovered"] == "0.00"


def test_the_list_pages_and_the_bill_shows_its_complaints(buyer, billed):
    c, _ = _draft(buyer, billed)
    page = call(buyer, "get", f"{_url(billed)}?view=draft").json()
    assert page["count"] == 1 and page["results"][0]["items"]
    assert page["totals"]["value"] == c["value_affected"]
    found = call(buyer, "get", f"{_url(billed)}?view=all&type=moisture").json()
    assert found["count"] == 1
    conn = call(
        buyer,
        "get",
        f"companies/{billed['company']}/connections/purchase_invoice/{billed['invoice']}/",
    ).json()
    kinds = [k["type"] for g in conn["groups"] for k in g["kinds"]]
    assert "supplier_complaint" in kinds
    pdf = call(buyer, "get", f"supplier-complaints/{c['id']}/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_a_draft_can_be_deleted(buyer, billed):
    c, _ = _draft(buyer, billed)
    assert call(buyer, "delete", f"supplier-complaints/{c['id']}/").status_code == 204


def _mailed(client, g, alpha, **send):
    import re

    with use_tenant(alpha):
        MailAccount.objects.get_or_create(
            company_id=g["company"],
            defaults={"address": "purchase@x.in", "from_name": "Purchase",
                      "password": secrets.lock("app-password")},
        )  # fmt: skip
    c, _ = _draft(client, g, reply_by=(TODAY + timedelta(days=3)).isoformat())
    link = f"supplier-complaints/{c['id']}/mail/"
    draft = call(client, "get", link).json()
    assert draft["first"] and draft["reply_by"]
    body = {"to": ["sales@dtt.in"], "cc": [], "subject": draft["subject"],
            "message": draft["message"], **send}  # fmt: skip
    done = call(client, "post", link, body)
    assert done.status_code == 200, done.json()
    m = outbox.outbox[-1]
    found = re.search(r"#/complaint-reply/([\w-]+)", m.body)
    assert found and "Reply to this Complaint" in m.alternatives[0][0]
    return done.json(), found.group(1)


def _public(method, token, data=None, path="", multipart=False):
    from django.test import Client

    from tests.test_purchase_orders import HOST

    client = Client(enforce_csrf_checks=True)  # a stranger's browser
    kwargs = {"HTTP_HOST": HOST}
    if data is not None:
        kwargs["data"] = data
        if not multipart:
            kwargs["content_type"] = "application/json"
    return getattr(client, method)(f"/api/v1/public/complaint/{token}/{path}", **kwargs)


def test_the_supplier_replies_through_the_link_and_we_are_told(buyer, owner, billed, alpha):
    from django.core.files.uploadedfile import SimpleUploadedFile

    from core.models import Attachment, Notification

    c, token = _mailed(buyer, billed, alpha)
    page = _public("get", token).json()
    assert page["state"] == "open" and page["number"] == c["number"]
    assert page["bill_no"] == "DTT/1201" and page["lines"][0]["affected"].startswith("100")
    assert "events" not in page and "amount_recovered" not in page  # nothing internal
    assert _public("get", token, path="pdf/").content.startswith(b"%PDF")
    assert _public("get", "not-a-real-code").status_code == 404
    assert _public("post", token, {"answer": "maybe", "name": "A", "text": "x"}).status_code == 400
    assert _public("post", token, {"answer": "accept", "name": " ", "text": "x"}).status_code == 400
    note = SimpleUploadedFile("cn.pdf", b"%PDF-1.4 credit note", content_type="application/pdf")
    res = _public("post", token, {"answer": "accept", "name": "Anil Gurung",
                                  "text": "We will replace the 10 bags.", "file": note},
                  multipart=True)  # fmt: skip
    assert res.status_code == 200, res.json()
    assert res.json()["replies"][0]["answer_label"] == "We accept, will act"
    seen = call(buyer, "get", f"supplier-complaints/{c['id']}/").json()
    assert seen["status"] == "replied"
    reply = next(e for e in seen["events"] if e["kind"] == "reply")
    assert reply["who"] == "Anil Gurung" and reply["answer_label"] == "We accept, will act"
    with use_tenant(alpha):
        got = Attachment.objects.get(record_type="supplier_complaint", record_id=c["id"])
        assert got.source == "Supplier" and got.filename == "cn.pdf"
        assert Notification.objects.filter(title__contains=c["number"]).exists()
    # Settled: the page only shows it.
    call(buyer, "post", f"supplier-complaints/{c['id']}/resolve/",
         {"outcome": "explanation", "amount_recovered": "0", "settled_note": "ok"})  # fmt: skip
    assert _public("get", token).json()["state"] == "done"
    assert (
        _public("post", token, {"answer": "disagree", "name": "A", "text": "x"}).status_code == 400
    )


def test_the_reminder_goes_once_on_the_reply_date_when_ticked(buyer, billed, alpha):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from buying import complaints
    from buying.models import SupplierComplaint

    c, _ = _mailed(buyer, billed, alpha, auto_remind=True)
    assert c["auto_remind"] is True
    day = TODAY + timedelta(days=3)
    ist = ZoneInfo("Asia/Kolkata")
    sent_before = len(outbox.outbox)
    with use_tenant(alpha):
        early = datetime(day.year, day.month, day.day, 8, tzinfo=ist)
        assert complaints.remind_due(early) == (0, 0)  # before 9 am
        eve = day - timedelta(days=1)
        before = datetime(eve.year, eve.month, eve.day, 10, tzinfo=ist)
        assert complaints.remind_due(before) == (0, 0)  # not yet due
        at = datetime(day.year, day.month, day.day, 10, tzinfo=ist)
        assert complaints.remind_due(at) == (1, 0)
        assert complaints.remind_due(at) == (0, 0)  # only once
        assert SupplierComplaint.objects.get(pk=c["id"]).reminded_on == day
    m = outbox.outbox[-1]
    assert len(outbox.outbox) == sent_before + 1
    assert m.subject.startswith("Reminder: ") and m.to == ["sales@dtt.in"]
    assert "#/complaint-reply/" in m.body
    seen = call(buyer, "get", f"supplier-complaints/{c['id']}/").json()
    assert seen["events"][-1]["kind"] == "reminder" and "automatic" in seen["events"][-1]["text"]


def test_no_reminder_when_not_ticked_or_answered(buyer, billed, alpha):
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from buying import complaints

    _mailed(buyer, billed, alpha)  # not ticked
    c, token = _mailed(buyer, billed, alpha, auto_remind=True)
    _public("post", token, {"answer": "details", "name": "Anil", "text": "Which bags?"})
    day = TODAY + timedelta(days=5)
    with use_tenant(alpha):
        at = datetime(day.year, day.month, day.day, 10, tzinfo=ZoneInfo("Asia/Kolkata"))
        assert complaints.remind_due(at) == (0, 0)
