"""Quality checks at receiving, part 2 (Sidharth, 2026-12-12, mockups/quality-
receiving/2 and 3): Receipt Checks on the goods receipt, and the Quality
Inspection made for each batch of a checked item."""

import pytest

from core.models import Batch, Company, Item, Notification, QualityCheckList
from tenancy.context import use_tenant
from tests.test_goods_receipts import grn, receipt, store, tea_line, url  # noqa: F401
from tests.test_purchase_orders import buyer, call, client_for, owner, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

RAW_TEA = {
    "name": "Raw Tea Receiving",
    "checks": [
        {
            "name": "Moisture",
            "kind": "reading",
            "max_value": "7",
            "unit": "%",
            "each_package": True,
            "must_pass": True,
        },
        {"name": "Liquor And Aroma", "kind": "pass_fail"},
    ],
}
UNLOADING = {"name": "Unloading", "checks": [{"name": "Seal Intact", "kind": "pass_fail"}]}


@pytest.fixture
def quality(alpha):
    return client_for(alpha, "qc@x.in", "quality")


@pytest.fixture
def checked(alpha, grn, owner):  # noqa: F811
    """Tea ticked for quality checks with its own list; the company's Receipt Checks set."""
    raw = call(owner, "post", "quality-check-lists/", RAW_TEA)
    assert raw.status_code == 201, raw.json()
    unloading = call(owner, "post", "quality-check-lists/", UNLOADING).json()
    put = {"company": grn["company"], "receipt_check_list": unloading["id"]}
    assert call(owner, "put", "quality-settings/", put).status_code == 200
    with use_tenant(alpha):
        Item.objects.filter(pk=grn["tea"]).update(
            qc_required=True, qc_check_list=QualityCheckList.objects.get(pk=raw.json()["id"])
        )
    return grn


def _bags(g):
    puts = [{"location": g["bin1"], "batch_number": "HT-26-118", "qty": "0",
             "packages": 25, "package_type": "bag", "package_qty": "24"}]  # fmt: skip
    return tea_line(g, "600", puts=puts)


def _received(store, g):  # noqa: F811
    """A receipt of 25 bags of tea, Receipt Checks answered, submitted."""
    draft = call(store, "post", url(g), receipt(g, [_bags(g)]))
    assert draft.status_code == 201, draft.json()
    body = draft.json()
    assert [c["name"] for c in body["receipt_checks"]] == ["Seal Intact"]
    refused = call(store, "post", f"goods-receipts/{body['id']}/submit/")
    assert refused.status_code == 400
    assert "Seal Intact" in str(refused.json())
    answers = [{"position": 1, "answer": "fail", "note": "Seal broken"}]
    patched = call(
        store,
        "patch",
        f"goods-receipts/{body['id']}/",
        receipt(g, [_bags(g)], receipt_checks=answers, submit=True),
    )
    assert patched.status_code == 200, patched.json()
    done = patched.json()
    assert done["status"] == "submitted"
    assert done["receipt_checks"][0]["passed"] is False  # noted, does not stop the receipt
    return done


def _inspection(client, done):
    (qi,) = done["inspections"]
    got = call(client, "get", f"quality-inspections/{qi['id']}/")
    assert got.status_code == 200, got.json()
    return got.json()


def test_a_checked_batch_waits_in_quarantine_for_its_inspection(store, quality, checked, alpha):  # noqa: F811
    done = _received(store, checked)
    qi = _inspection(quality, done)
    assert qi["status"] == "draft" and qi["batch_number"] == "HT-26-118"
    assert qi["check_list_name"] == "Raw Tea Receiving (Item)"
    assert (qi["package_count"], len(qi["sample"])) == (25, 6)  # √25 + 1
    # Spread across the lot, from the first bag to the last.
    numbers = [p["id"] for p in qi["packages"]]
    assert qi["sample"][0] == numbers[0] and qi["sample"][-1] == numbers[-1]
    assert [c["name"] for c in qi["checks"]] == ["Moisture", "Liquor And Aroma"]
    assert qi["batch_status"] == "quarantine"
    assert qi["receipt_checks"] == [{"name": "Seal Intact", "passed": False, "note": "Seal broken"}]
    with use_tenant(alpha):
        assert Notification.objects.filter(title__contains="waiting for QC").exists()
    rows = call(store, "get", url(checked) + "?page=1").json()["results"]
    assert rows[0]["qc"] == "Waiting"


def _answers(qi, moisture):
    readings = {str(pk): v for pk, v in zip(qi["sample"], moisture, strict=True)}
    return [
        {"position": 1, "readings": readings},
        {"position": 2, "answer": "pass"},
    ]


def test_a_failed_must_pass_check_rejects_the_batch(store, quality, checked, alpha):  # noqa: F811
    qi = _inspection(quality, _received(store, checked))
    wet = ["5.8", "6.1", "5.9", "6.0", "9.4", "8.8"]
    body = {"checks": _answers(qi, wet), "result": "pass"}
    saved = call(quality, "patch", f"quality-inspections/{qi['id']}/", body)
    assert saved.status_code == 200, saved.json()
    assert saved.json()["checks"][0]["passed"] is False
    refused = call(quality, "post", f"quality-inspections/{qi['id']}/submit/")
    assert refused.status_code == 400
    assert "Must-pass check failed (Moisture)" in str(refused.json())
    # Only an Owner may release it anyway.
    anyway = {"released_anyway": True, "anyway_reason": "Dried"}
    assert call(quality, "patch", f"quality-inspections/{qi['id']}/", anyway).status_code == 403
    body = {"result": "reject", "remarks": "Water at lorry floor", "submit": True}
    done = call(quality, "patch", f"quality-inspections/{qi['id']}/", body)
    assert done.status_code == 200, done.json()
    assert "/QI/" in done.json()["number"]
    assert done.json()["batch_status"] == "rejected"
    with use_tenant(alpha):
        assert Notification.objects.filter(title__startswith="Quality rejected").exists()


def test_pass_releases_and_an_owner_cancel_holds_it_again(store, quality, owner, checked):  # noqa: F811
    done = _received(store, checked)
    qi = _inspection(quality, done)
    unanswered = call(quality, "post", f"quality-inspections/{qi['id']}/submit/")
    assert "give a result for each package" in str(unanswered.json())
    body = {"checks": _answers(qi, ["6"] * 6), "result": "pass", "submit": True}
    passed = call(quality, "patch", f"quality-inspections/{qi['id']}/", body)
    assert passed.status_code == 200, passed.json()
    assert passed.json()["batch_status"] == "released"
    rows = call(store, "get", url(checked) + "?page=1").json()["results"]
    assert rows[0]["qc"] == "Passed"
    # The receipt cannot be cancelled while its inspection stands.
    gone = call(owner, "post", f"goods-receipts/{done['id']}/cancel/", {"reason": "Wrong"})
    assert gone.status_code == 400 and "cancel it first" in str(gone.json())
    assert (
        call(
            quality, "post", f"quality-inspections/{qi['id']}/cancel/", {"reason": "x"}
        ).status_code
        == 403
    )
    back = call(owner, "post", f"quality-inspections/{qi['id']}/cancel/", {"reason": "Retest"})
    assert back.json()["batch_status"] == "quarantine"
    gone = call(owner, "post", f"goods-receipts/{done['id']}/cancel/", {"reason": "Wrong"})
    assert gone.status_code == 200, gone.json()


def test_an_owner_releases_anyway_with_a_reason(store, quality, owner, checked):  # noqa: F811
    qi = _inspection(quality, _received(store, checked))
    wet = ["8"] + ["6"] * 5
    call(
        quality,
        "patch",
        f"quality-inspections/{qi['id']}/",
        {"checks": _answers(qi, wet), "result": "pass"},
    )
    no_reason = call(
        owner,
        "patch",
        f"quality-inspections/{qi['id']}/",
        {"released_anyway": True, "submit": True},
    )
    assert no_reason.status_code == 400 and "reason" in str(no_reason.json())
    body = {"released_anyway": True, "anyway_reason": "Re-dried, moisture 6.2", "submit": True}
    done = call(owner, "patch", f"quality-inspections/{qi['id']}/", body)
    assert done.status_code == 200, done.json()
    assert done.json()["batch_status"] == "released" and done.json()["released_anyway"]


def test_no_receipt_checks_and_unchecked_items_make_nothing(store, grn, alpha):  # noqa: F811
    done = call(store, "post", url(grn), receipt(grn, [_bags(grn)], submit=True))
    assert done.status_code == 201, done.json()
    assert done.json()["receipt_checks"] == [] and done.json()["inspections"] == []
    with use_tenant(alpha):
        assert Batch.objects.get(number="HT-26-118").status == "released"
        assert Company.objects.get(pk=grn["company"]).receipt_check_list is None
