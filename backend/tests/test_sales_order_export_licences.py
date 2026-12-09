# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Export sales orders under advance and EPCG licences (Sidharth, 2026-12-09,
preview mockups/so-export-licence/2): an overseas customer's line is split over
advance licences by quantity, the licence ending first taking what it has left;
each line picks the EPCG licence its export counts for."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import (
    AdvanceLicence,
    AdvanceLicenceExport,
    EpcgLicence,
    EpcgLicenceImport,
    EpcgLicenceProduct,
)
from core.models import Company
from tenancy.context import use_tenant
from tests.test_purchase_orders import TODAY
from tests.test_sales_orders import call, order, owner, seller, url, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

DAY = datetime.timedelta(days=1)


@pytest.fixture
def licences(world):
    """Two advance licences for Green Tea (in Packets) and one EPCG licence for HSN 0902."""
    with use_tenant(world["tenant"]):
        company = Company.objects.get(pk=world["company"])

        def advance(number, ends, qty):
            lic = AdvanceLicence.objects.create(
                company=company, number=number, licence_date=TODAY - 30 * DAY,
                port_code="INCCU1", import_till=TODAY + 300 * DAY, export_till=ends,
            )  # fmt: skip
            x = AdvanceLicenceExport.objects.create(
                licence=lic, serial=1, description="Tea in packets", hsn="0902",
                qty=D(qty), unit_id=world["pcs"], value_fc=D("1000"), value_inr=D("84500"),
            )  # fmt: skip
            x.items.set([world["tea"]])
            return lic, x

        soon, soon_line = advance("0211009870", TODAY + 100 * DAY, "100")
        later, later_line = advance("0211010066", TODAY + 400 * DAY, "5000")
        epcg = EpcgLicence.objects.create(
            company=company, number="0231010599", licence_date=TODAY - 60 * DAY,
            port_code="INCCU1", import_till=TODAY + 600 * DAY,
            obligation_till=TODAY + 2000 * DAY, duty_saved_limit=D("1000000"),
        )  # fmt: skip
        EpcgLicenceImport.objects.create(
            licence=epcg, serial=1, description="Tea Bag Machine", qty=D("1"),
            unit_id=world["pcs"],
        )  # fmt: skip
        EpcgLicenceProduct.objects.create(licence=epcg, serial=1, description="Tea", hsn="0902")
    return {
        "soon": soon.pk, "soon_line": soon_line.pk, "later": later.pk,
        "later_line": later_line.pk, "epcg": epcg.pk,
    }  # fmt: skip


def _fill(client, w, lines, order_id=None):
    body = {"order_date": TODAY.isoformat(), "lines": lines}
    if order_id:
        body["order"] = order_id
    r = call(client, "post", f"companies/{w['company']}/sales-orders/export-licences/", body)
    assert r.status_code == 200, r.json()
    return r.json()


def _line(w, qty="25", parts=None, epcg=None):
    return {
        "item": w["tea"], "unit": w["case"], "qty": qty, "rate": "2280",
        "licence_parts": parts or [], "epcg_licence": epcg,
    }  # fmt: skip


def test_a_line_fills_in_split_over_licences_ending_first(seller, world, licences):
    got = _fill(seller, world, [{"item": world["tea"], "unit": world["case"], "qty": "25"}])
    assert [r["id"] for r in got["advance"]] == [licences["soon_line"], licences["later_line"]]
    assert [e["number"] for e in got["epcg"]] == ["0231010599"]
    # 25 Cartons = 600 Packets: the licence ending first has 100 Packets left, which
    # is 4 whole Cartons; the next takes the other 21.
    fill = got["fills"][0]
    assert fill["parts"] == [
        {"export_line": licences["soon_line"], "qty": "4"},
        {"export_line": licences["later_line"], "qty": "21"},
    ]
    assert fill["epcg"] == licences["epcg"]  # the only EPCG licence for HSN 0902
    # The form's boxes follow the lines as they stand, before Save.
    line = {"item": world["tea"], "unit": world["case"], "qty": "25", "rate": "2280"}
    got = _fill(
        seller, world,
        [{**line, "licence_parts": fill["parts"], "epcg_licence": fill["epcg"]}],
    )  # fmt: skip
    rows = {r["number"]: r for r in got["summary"]["advance"]}
    assert (rows["0211009870"]["this_qty"], rows["0211009870"]["after_qty"]) == ("96.000", "4.000")
    assert rows["0211010066"]["this_qty"] == "504.000"
    assert got["summary"]["epcg"][0]["this"] == "57000.00"


def test_an_export_order_keeps_its_split_and_epcg(seller, world, licences):
    parts = [
        {"export_line": licences["soon_line"], "qty": "4"},
        {"export_line": licences["later_line"], "qty": "20"},
    ]
    made = call(
        seller, "post", url(world),
        order(world, "abroad", lines=[_line(world, parts=parts, epcg=licences["epcg"])]),
    )  # fmt: skip
    assert made.status_code == 201, made.json()
    so = made.json()
    ln = so["lines"][0]
    assert [(p["number"], p["qty"]) for p in ln["licence_parts"]] == [
        ("0211009870", "4"),
        ("0211010066", "20"),
    ]
    assert ln["epcg_number"] == "0231010599"
    rows = {r["number"]: r for r in so["export_licences"]["advance"]}
    assert rows["0211009870"]["this_qty"] == "96.000"
    assert rows["0211009870"]["after_qty"] == "4.000"
    assert rows["0211010066"]["after_qty"] == "4520.000"
    [e] = so["export_licences"]["epcg"]
    assert e["this"] == "57000.00"  # the line's value: 25 Cartons × 2,280
    # Submitted, the order holds the licences: the next order finds less left.
    done = call(seller, "post", f"sales-orders/{so['id']}/submit/", {})
    assert done.status_code == 200, done.json()
    got = _fill(seller, world, [{"item": world["tea"], "unit": world["case"], "qty": "1"}])
    left = {r["id"]: r["left_qty"] for r in got["advance"]}
    assert left == {licences["soon_line"]: "4.000", licences["later_line"]: "4520.000"}
    # 1 Carton = 24 Packets: more than the 4 left on the first, so all from the next.
    assert got["fills"][0]["parts"] == [{"export_line": licences["later_line"], "qty": "1"}]


def test_a_split_is_checked_on_save(seller, world, licences):
    def save(customer="abroad", **line):
        return call(
            seller, "post", url(world), order(world, customer, lines=[_line(world, **line)])
        )

    over = save(parts=[{"export_line": licences["soon_line"], "qty": "5"}])  # 120 > 100 Packets
    assert "has only 100" in str(over.json()) and "left to export" in str(over.json())
    much = save(
        qty="10",
        parts=[
            {"export_line": licences["soon_line"], "qty": "4"},
            {"export_line": licences["later_line"], "qty": "7"},
        ],
    )
    assert "more than the line" in str(much.json())
    home = save("local", parts=[{"export_line": licences["later_line"], "qty": "1"}])
    assert "overseas customer" in str(home.json())
    with use_tenant(world["tenant"]):
        AdvanceLicenceExport.objects.get(pk=licences["later_line"]).items.clear()
        EpcgLicenceProduct.objects.filter(licence_id=licences["epcg"]).update(hsn="21012010")
    unlinked = save(parts=[{"export_line": licences["later_line"], "qty": "1"}])
    assert "Our Items" in str(unlinked.json())
    wrong_hsn = save(epcg=licences["epcg"])
    assert "Products That Count" in str(wrong_hsn.json())
    plain = save()  # no licence at all: a plain export
    assert plain.status_code == 201, plain.json()


def test_submit_checks_again_what_other_orders_took(seller, world, licences):
    parts = [{"export_line": licences["soon_line"], "qty": "4"}]
    body = order(world, "abroad", lines=[_line(world, qty="4", parts=parts)])
    first = call(seller, "post", url(world), body).json()
    second = call(seller, "post", url(world), body).json()  # both drafts fit on their own
    assert call(seller, "post", f"sales-orders/{first['id']}/submit/", {}).status_code == 200
    late = call(seller, "post", f"sales-orders/{second['id']}/submit/", {})
    assert late.status_code == 400 and "left to export" in str(late.json())


def test_licence_pages_list_the_export_orders(seller, owner, world, licences):
    parts = [{"export_line": licences["later_line"], "qty": "10"}]
    body = order(
        world, "abroad", lines=[_line(world, qty="10", parts=parts, epcg=licences["epcg"])]
    )
    so = call(seller, "post", url(world), body).json()
    call(seller, "post", f"sales-orders/{so['id']}/submit/", {})
    page = call(owner, "get", f"advance-licences/{licences['later']}/").json()
    assert page["exports"][0]["on_order_qty"] == "240.000"
    assert [o["customer_name"] for o in page["export_orders"]] == ["Leaf GmbH"]
    epcg = call(owner, "get", f"epcg-licences/{licences['epcg']}/").json()
    assert [o["value"] for o in epcg["export_orders"]] == ["22800.00"]
    assert epcg["export_on_order"] == "22800.00"
