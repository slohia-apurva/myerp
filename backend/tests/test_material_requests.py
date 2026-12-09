"""Material Request to Customer (Sidharth, 2026-12-09, previews
mockups/customer-material-request/1-5): Submit of a sales order whose draft
manufacturing orders lack the customer's own goods makes ONE draft request to
that customer, a material needed by both products on one line with the total;
a person submits it and mails it with where the goods are to go and both item
codes. Nothing is mailed by itself."""

from decimal import Decimal

import pytest

from core.models import Branch, Item, ItemGstRate, ItemPlan, Party, PartyItemName
from selling.models import MaterialRequest
from tenancy.context import use_tenant
from tests.test_boms import add_item, bom, line
from tests.test_sales_orders import (  # noqa: F401  (fixtures)
    TODAY,
    call,
    order,
    owner,
    seller,
    url,
    world,
)
from tests.test_stock_check import planned  # noqa: F401  (fixture)

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]


@pytest.fixture
def _secrets_key(settings):
    from cryptography.fernet import Fernet

    settings.MYERP_SECRETS_KEY = Fernet.generate_key().decode()


@pytest.fixture
def job(owner, planned):  # noqa: F811
    """Two job work products for Organic Harvest Foods: Green Tea (a Carton of
    24 Packets takes 2.4 Kg of their blend and 24 of their tins) and Masala
    Pouch (a Packet takes 1 Kg of the blend and one of their pouches)."""
    w = planned
    with use_tenant(w["tenant"]):
        party = Party.objects.get(name="Organic Harvest Foods")
        ItemPlan.objects.filter(item_id=w["tea"]).delete()
        Item.objects.filter(pk=w["tea"]).update(
            default_request_type=Item.MANUFACTURE, min_order_qty=None, retention_sample_qty=None
        )
    theirs = {"default_request_type": Item.CUSTOMER_PROVIDED, "customer_id": party.pk}
    blend = add_item(w, "OHF Assam Blend", **theirs)
    tin = add_item(w, "OHF Printed Tin", unit="pcs", **theirs)
    pouch = add_item(w, "OHF Printed Pouch", unit="pcs", **theirs)
    masala = add_item(w, "Masala Pouch", unit="pcs", default_request_type=Item.MANUFACTURE)
    with use_tenant(w["tenant"]):
        ItemGstRate.objects.create(item_id=masala, valid_from=TODAY.replace(day=1), rate="5")
        PartyItemName.objects.create(item_id=blend, party=party, code="OHF-BLD-07")
    for body in (
        bom(w, "tea", [line(blend, "2.4", w["kg"]), line(tin, "24", w["pcs"])]),
        bom(w, masala, [line(blend, "1", w["kg"]), line(pouch, "1", w["pcs"])], unit="pcs"),
    ):
        made = call(owner, "post", "boms/", body)
        assert made.status_code == 201, made.json()
    return {**w, "party": party.pk, "blend": blend, "tin": tin, "pouch": pouch, "masala": masala}


def submit_both(client, w) -> dict:
    lines = [
        {"item": w["tea"], "unit": w["case"], "qty": "10", "rate": "2280"},  # 240 Packets
        {"item": w["masala"], "unit": w["pcs"], "qty": "50", "rate": "300"},
    ]
    made = call(client, "post", url(w), order(w, lines=lines, submit=True))
    assert made.status_code == 201, made.json()
    return made.json()


def test_short_customer_goods_go_on_one_draft_request_with_common_items_added(seller, owner, job):  # noqa: F811, E501
    w = job
    so = submit_both(seller, w)
    asks = [n for n in so["shortages"] if n["action"] == "ask"]
    assert sorted((n["item_name"], n["short"]) for n in asks) == [
        ("OHF Assam Blend", "24"),  # 240 Packets × 0.1 Kg
        ("OHF Assam Blend", "50"),
        ("OHF Printed Pouch", "50"),
        ("OHF Printed Tin", "240"),
    ]
    assert len({n["request"] for n in asks}) == 1
    with use_tenant(w["tenant"]):
        [req] = MaterialRequest.objects.filter(sales_order_id=so["id"])
        assert (req.status, req.number, req.branch_id) == ("draft", "", w["branch"])
        assert req.customer_id == w["local"]
        rows = {ln.item_id: ln for ln in req.lines.all()}
        assert rows[w["blend"]].qty == Decimal("74")  # 24 + 50 on one line
        assert len(rows[w["blend"]].uses) == 2
        assert rows[w["tin"]].qty == Decimal("240") and rows[w["pouch"]].qty == Decimal("50")
        assert req.needed_by is not None and req.needed_by >= TODAY
    # Planning again asks for nothing more: the draft's goods count as coming.
    again = call(seller, "post", f"sales-orders/{so['id']}/plan/", {})
    assert again.status_code == 200, again.json()
    with use_tenant(w["tenant"]):
        assert MaterialRequest.objects.filter(sales_order_id=so["id"]).count() == 1
    # The order's Connections list it.
    seen = call(seller, "get", f"companies/{w['company']}/connections/sales_order/{so['id']}/")
    assert seen.status_code == 200, seen.json()
    assert "material_request" in str(seen.json())
    # The manufacturing orders it is for (seen by those who may see production).
    mine = call(owner, "get", f"companies/{w['company']}/connections/material_request/{req.pk}/")
    assert mine.status_code == 200, mine.json()
    assert "manufacturing_order" in str(mine.json())


def test_submit_then_mail_with_where_to_send_and_both_codes(owner, job, _secrets_key):  # noqa: F811
    from django.core import mail as outbox

    from core import secrets
    from core.models import MailAccount, PartyContact

    w = job
    with use_tenant(w["tenant"]):
        Branch.objects.filter(pk=w["branch"]).update(
            address="Plot 14, Sankrail Food Park",
            city="Howrah",
            pincode="711302",
            contact_person="Amit Das",
            phone="9830012345",
            email="stores@apurvam.in",
        )
    so = submit_both(owner, w)
    [ask] = [n for n in so["shortages"] if n["action"] == "ask"][:1]
    rid = ask["request"]
    link = f"material-requests/{rid}/"
    assert call(owner, "get", link + "mail/").status_code == 400  # a draft is not mailed
    # The draft can be changed: less of the tin.
    got = call(owner, "get", link).json()
    lines = [
        {"item": ln["item"], "qty": "200" if ln["item"] == w["tin"] else ln["qty"]}
        for ln in got["lines"]
    ]
    body = {
        "customer": got["customer"],
        "branch": got["branch"],
        "request_date": got["request_date"],
        "needed_by": got["needed_by"],
        "notes": got["notes"],
        "lines": lines,
    }
    saved = call(owner, "patch", link, body)
    assert saved.status_code == 200, saved.json()
    blend = next(ln for ln in saved.json()["lines"] if ln["item"] == w["blend"])
    assert blend["customer_code"] == "OHF-BLD-07" and len(blend["uses"]) == 2
    # Another customer's goods or ours are refused.
    wrong = call(owner, "patch", link, {**body, "lines": [{"item": w["loose"], "qty": "1"}]})
    assert wrong.status_code == 400
    done = call(owner, "post", link + "submit/")
    assert done.status_code == 200, done.json()
    req = done.json()
    assert req["status"] == "submitted" and req["number"]
    assert any("Sankrail Food Park" in x for x in req["deliver_to"])
    assert call(owner, "patch", link, body).status_code == 400  # fixed now

    with use_tenant(w["tenant"]):
        PartyContact.objects.create(party_id=w["party"], name="OHF Purchase", email="p@ohf.in")
        MailAccount.objects.create(
            company_id=w["company"], address="accounts@x.in", from_name="Accounts",
            password=secrets.lock("app-password"),
        )  # fmt: skip
    draft = call(owner, "get", link + "mail/").json()
    assert draft["mail_ready"] is True
    assert draft["to"] == [{"name": "OHF Purchase", "email": "p@ohf.in"}]
    assert {"name": "Main store", "email": "stores@apurvam.in"}["email"] in str(draft["cc"])
    assert req["number"] in draft["subject"]
    assert "Sankrail Food Park" in draft["closing"] and "Amit Das" in draft["closing"]
    row = next(r for r in draft["rows"] if r["their_code"])
    assert row["their_code"] == "OHF-BLD-07" and row["our_code"].startswith("ITEM-")
    pdf = call(owner, "get", link + "pdf/")
    assert pdf.status_code == 200 and pdf.content[:4] == b"%PDF"
    sent = call(
        owner,
        "post",
        link + "mail/",
        {
            "to": ["p@ohf.in"],
            "cc": ["stores@apurvam.in"],
            "subject": draft["subject"],
            "message": draft["message"],
            "closing": draft["closing"],
        },
    )
    assert sent.status_code == 200, sent.json()
    m = outbox.outbox[-1]
    assert m.to == ["p@ohf.in"] and len(m.attachments) == 1
    assert "OHF-BLD-07 (our ITEM-" in m.body and "Amit Das" in m.body
    assert "p@ohf.in" in call(owner, "get", link).json()["mailed"]["text"]
    # Cancel with a reason.
    assert call(owner, "post", link + "cancel/", {"reason": ""}).status_code == 400
    gone = call(owner, "post", link + "cancel/", {"reason": "Customer sends with next lot"})
    assert gone.status_code == 200 and gone.json()["status"] == "cancelled"


def test_cancelling_the_order_drops_its_draft_requests(owner, job):  # noqa: F811
    w = job
    so = submit_both(owner, w)
    cancelled = call(owner, "post", f"sales-orders/{so['id']}/cancel/", {"reason": "Changed"})
    assert cancelled.status_code == 200, cancelled.json()
    with use_tenant(w["tenant"]):
        assert not MaterialRequest.objects.filter(sales_order_id=so["id"]).exists()


def test_the_list_and_options(owner, job):  # noqa: F811
    w = job
    submit_both(owner, w)
    page = call(owner, "get", f"companies/{w['company']}/material-requests/?view=draft")
    assert page.status_code == 200, page.json()
    [row] = page.json()["results"]
    assert row["customer_name"] == "Organic Harvest Foods" and row["lines_count"] == 3
    opts = call(
        owner, "get", f"companies/{w['company']}/material-requests/options/?customer={w['local']}"
    ).json()
    assert [c["id"] for c in opts["customers"]] == [w["local"]]
    assert {i["id"] for i in opts["items"]} == {w["blend"], w["tin"], w["pouch"]}


def test_stock_receipts_against_the_request_fill_received_and_pending(owner, job):  # noqa: F811
    """Part 2: the customer's Stock Receipt picks "Against Request"; each line's
    Received counts the submitted receipts, the request is Received when all
    came, and a cancelled receipt takes it back."""
    w = job
    so = submit_both(owner, w)
    [ask] = [n for n in so["shortages"] if n["action"] == "ask"][:1]
    rid = ask["request"]
    assert call(owner, "post", f"material-requests/{rid}/submit/").status_code == 200
    form = call(
        owner,
        "get",
        f"companies/{w['company']}/customer-stock/form/?kind=receipt&customer={w['local']}",
    ).json()
    [offered] = form["requests"]
    assert offered["id"] == rid and len(offered["lines"]) == 3

    def receipt(lines, **more):
        body = {
            "kind": "receipt",
            "customer": w["local"],
            "branch": w["branch"],
            "entry_date": TODAY.isoformat(),
            "material_request": rid,
            "lines": [
                {
                    "item": item,
                    "unit": unit,
                    "puts": [
                        {
                            "location": w["bin"],
                            "packages": 1,
                            "package_type": "bag",
                            "package_qty": qty,
                        }
                    ],
                }
                for item, unit, qty in lines
            ],
            "submit": True,
            **more,
        }
        made = call(owner, "post", f"companies/{w['company']}/customer-stock/", body)
        assert made.status_code == 201, made.json()
        return made.json()

    first = receipt([(w["blend"], w["kg"], "50"), (w["tin"], w["pcs"], "240")])
    assert first["material_request_number"]
    req = call(owner, "get", f"material-requests/{rid}/").json()
    got = {ln["item"]: (ln["received"], ln["pending"]) for ln in req["lines"]}
    assert got[w["blend"]] == ("50", "24") and got[w["tin"]] == ("240", "0")
    assert req["status"] == "submitted" and req["lines_received"] == 1
    receipt([(w["blend"], w["kg"], "24"), (w["pouch"], w["pcs"], "50")])
    req = call(owner, "get", f"material-requests/{rid}/").json()
    assert req["status"] == "received" and req["lines_received"] == 3
    assert call(owner, "get", form_url := (
        f"companies/{w['company']}/customer-stock/form/?kind=receipt&customer={w['local']}"
    )).json()["requests"] == []  # fmt: skip
    # Cancelling a receipt puts its goods back on Pending.
    gone = call(owner, "post", f"customer-stock/{first['id']}/cancel/", {"reason": "Wrong lot"})
    assert gone.status_code == 200, gone.json()
    req = call(owner, "get", f"material-requests/{rid}/").json()
    assert req["status"] == "submitted"
    assert len(call(owner, "get", form_url).json()["requests"]) == 1
    # Another customer's request is refused.
    with use_tenant(w["tenant"]):
        MaterialRequest.objects.filter(pk=rid).update(customer_id=w["far"])
    wrong = call(
        owner,
        "post",
        f"companies/{w['company']}/customer-stock/",
        {
            "kind": "receipt",
            "customer": w["local"],
            "branch": w["branch"],
            "entry_date": TODAY.isoformat(),
            "material_request": rid,
            "lines": [],
        },
    )
    assert wrong.status_code == 400 and "material_request" in wrong.json()
