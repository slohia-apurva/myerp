# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Purchase › Supplier-wise › Supplier Complaints, and complaints
lowering Supplier Performance's Quality (Sidharth, 2026-12-06, preview
mockups/supplier-complaints/3 v2)."""

import datetime
from decimal import Decimal as D

import pytest

from buying.models import PurchaseInvoice
from tenancy.context import use_tenant
from tests.test_goods_receipts import box_line, grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_invoices import received  # noqa: F401
from tests.test_purchase_orders import TODAY, buyer, call, owner, world  # noqa: F401
from tests.test_supplier_complaints import _draft, _secrets_key, billed  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

FROM = TODAY - datetime.timedelta(days=30)


def _sent(client, g, **more):
    c, tea = _draft(client, g, **more)
    done = call(client, "post", f"supplier-complaints/{c['id']}/mark-sent/", {"note": "Phoned"})
    assert done.status_code == 200, done.json()
    return done.json(), tea


def _report(client, g, **params):
    params.setdefault("from", FROM.isoformat())
    params.setdefault("to", TODAY.isoformat())
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{g['company']}/supplier-complaints-analysis/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def test_by_supplier_type_item_and_month(buyer, owner, billed):
    one, _ = _sent(buyer, billed)
    two, _ = _sent(buyer, billed, complaint_type="MOISTURE / musty smell")
    _draft(buyer, billed)  # drafts are left out
    call(owner, "post", f"supplier-complaints/{two['id']}/resolve/",
         {"outcome": "replaced", "amount_recovered": "1000"})  # fmt: skip
    data = _report(buyer, billed)
    s = data["summary"]
    assert (s["complaints"], s["bills"], s["open"]) == (2, 1, 1)
    assert s["pct"] == "200.0" and s["recovered"] == "1000.00" and s["avg_days"] == "0.0"
    assert D(s["value"]) == D(one["value_affected"]) * 2
    row = data["rows"][0]
    assert (row["label"], row["bills"], row["complaints"], row["open"]) == (
        one["supplier_name"], 1, 2, 1,
    )  # fmt: skip
    assert row["main"] == "moisture / Musty smell (2)"  # one type, whatever the capitals
    by_type = _report(buyer, billed, by="type")
    assert len(by_type["rows"]) == 1 and by_type["rows"][0]["bills"] is None
    assert by_type["main_label"] == "Main Supplier"
    by_item = _report(buyer, billed, by="item")
    assert by_item["rows"][0]["value"] == s["value"]
    assert _report(buyer, billed, by="month")["rows"][0]["bills"] == 1
    assert _report(buyer, billed, by="group")["rows"][0]["complaints"] == 2
    assert _report(buyer, billed, type="other")["summary"]["complaints"] == 0
    assert call(buyer, "get", f"companies/{billed['company']}/supplier-complaints-analysis/"
                "?by=nothing").status_code == 400  # fmt: skip
    # Each number opens the complaints behind it.
    url_ = f"companies/{billed['company']}/supplier-complaints/?view=all"
    behind = call(buyer, "get", f"{url_}&of_supplier={row['id']}&of_from={FROM}").json()
    assert behind["count"] == 2
    behind = call(buyer, "get", f"{url_}&of_type=Moisture%20/%20musty%20SMELL").json()
    assert behind["count"] == 2
    behind = call(buyer, "get", f"{url_}&of_item={by_item['rows'][0]['id']}").json()
    assert behind["count"] == 2
    assert call(buyer, "get", url_).json()["count"] == 3  # with the draft


def test_complaints_lower_the_quality_score(buyer, owner, billed, alpha):
    perf = f"companies/{billed['company']}/supplier-performance/?from={FROM}&to={TODAY}"
    before = call(buyer, "get", perf).json()["results"][0]
    assert before["complaints"] == 0 and before["quality_without"] is None
    c, _ = _sent(buyer, billed)
    with use_tenant(alpha):
        taxable = PurchaseInvoice.objects.get(pk=billed["invoice"]).taxable_total
    under = (D(c["value_affected"]) * 100 / taxable).quantize(D("0.01"))
    after = call(buyer, "get", perf).json()["results"][0]
    assert after["complaints"] == 1 and D(after["complaint_pct"]) == under
    quality = max(D(0), D(before["quality"]) - under * 10)
    assert D(after["quality"]) == quality.quantize(D("1"))
    assert after["quality_without"] == before["quality"]
    assert after["score"] < before["score"]
    # "Explanation Accepted" does not count; "Rejected by Supplier" does.
    call(owner, "post", f"supplier-complaints/{c['id']}/resolve/",
         {"outcome": "explanation", "amount_recovered": "0"})  # fmt: skip
    assert call(buyer, "get", perf).json()["results"][0]["score"] == before["score"]
    call(owner, "post", f"supplier-complaints/{c['id']}/reopen/", {})
    call(owner, "post", f"supplier-complaints/{c['id']}/resolve/",
         {"outcome": "rejected", "amount_recovered": "0"})  # fmt: skip
    assert call(buyer, "get", perf).json()["results"][0]["complaints"] == 1
    # The print has the column.
    assert call(buyer, "get", perf.replace("/?", "/pdf/?")).content.startswith(b"%PDF")


def test_mailed_on_a_schedule(buyer, billed, alpha):
    from core import report_kinds

    _sent(buyer, billed)
    report = report_kinds.get("supplier-complaints-analysis")
    with use_tenant(alpha):
        from accounts.models import User
        from core.models import Company

        user = User.objects.get(email="buyer@x.in")
        run = report_kinds.Run(
            user=user,
            company=Company.objects.get(pk=billed["company"]),
            params={"from": FROM.isoformat(), "to": TODAY.isoformat(), "by": "supplier"},
            start=FROM,
            end=TODAY,
        )
        built = report.build(run)
    assert built.rows == 1 and built.sheets[0]["rows"][-1][0] == "Total"
    assert "1 complaint" in built.summary
