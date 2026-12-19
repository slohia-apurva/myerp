# ruff: noqa: F811  (pytest fixtures are imported and then named as arguments)
"""Reports › Sales › TDS Deducted by Customers (Sidharth, 2026-12-16, preview
mockups/tds-deducted-by-customers/1): receipt TDS checked against Form 26AS."""

import io
import zipfile

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile

from core.models import Company, Ledger
from selling.models import Form26asLine
from selling.tds_customers import parse, quarter_end, quarter_of
from tenancy.context import use_tenant
from tests.test_delivery_notes import books  # noqa: F401
from tests.test_receipts import _receive, _url, accountant, sold  # noqa: F401
from tests.test_sales_orders import HOST, TODAY, call, owner, seller, world  # noqa: F401

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

TAN = "DELD12345E"


def form_26as(pan: str, year: int, deductor: str, tan: str, rows: list[tuple]) -> str:
    """A 26AS text file as TRACES exports it ("^"-separated)."""
    lines = [
        "Form 26AS",
        f"Permanent Account Number (PAN)^{pan}^Current Status of PAN^Active^Financial Year"
        f"^{year}-{str(year + 1)[2:]}^Assessment Year^{year + 1}-{str(year + 2)[2:]}",
        "PART-I - Details of Tax Deducted at Source",
        "Sr. No.^Name of Deductor^TAN of Deductor^^^^^Total Amount Paid / Credited"
        "^Total Tax Deducted #^Total TDS Deposited",
        f"1^{deductor}^{tan}^^^^^0.00^0.00^0.00",
        "^Sr. No.^Section 1^Transaction Date^Status of Booking*^Date of Booking^Remarks**"
        "^Amount Paid / Credited^Tax Deducted ##^TDS Deposited",
    ]
    for n, (section, day, paid, tds, booking) in enumerate(rows, 1):
        lines.append(f"^{n}^{section}^{day:%d-%b-%Y}^{booking}^^-^{paid}^{tds}^{tds}")
    lines += [
        "PART-II - Details of Tax Deducted at Source for 15G / 15H",
        "1^SOMEONE ELSE^MUMS11111A^^^^^1000.00^10.00^10.00",
    ]
    return "\n".join(lines)


def report(client, w, **params):
    q = "&".join(f"{k}={v}" for k, v in params.items())
    got = call(client, "get", f"companies/{w['company']}/tds-deducted-by-customers/?{q}")
    assert got.status_code == 200, got.json()
    return got.json()


def send(client, w, text: str | bytes, name="26AS.txt"):
    raw = text.encode() if isinstance(text, str) else text
    return client.post(
        f"/api/v1/companies/{w['company']}/tds-deducted-by-customers/upload/",
        {"file": SimpleUploadedFile(name, raw, content_type="text/plain")},
        HTTP_HOST=HOST,
    )


def _customer(w):
    with use_tenant(w["tenant"]):
        led = Ledger.objects.select_related("party").get(pk=w["customer"])
        pan = Company.objects.get(pk=w["company"]).pan
        return led, pan


def test_quarters():
    import datetime

    d = datetime.date
    assert quarter_of(d(2026, 11, 5)) == d(2026, 10, 1)
    assert quarter_end(d(2026, 10, 1)) == d(2026, 12, 31)
    assert quarter_end(d(2027, 1, 1)) == d(2027, 3, 31)
    assert quarter_end(d(2026, 4, 1)) == d(2026, 6, 30)


def test_parse_reads_part_one_only():
    import datetime

    got = parse(
        form_26as(
            "ABCDE1234F",
            2026,
            "Delhi Brew Co",
            TAN,
            [("194Q", datetime.date(2026, 11, 1), "47880.00", "45.60", "F")],
        )
    )
    assert got["pan"] == "ABCDE1234F" and got["year_start"] == datetime.date(2026, 4, 1)
    [line] = got["lines"]
    assert (line["tan"], line["section"], str(line["tds"]), line["booking"]) == (
        TAN,
        "194Q",
        "45.60",
        "F",
    )


def test_receipt_tds_is_matched_with_26as(sold, accountant, owner, seller):
    w = sold
    key = f"si-{w['inv']['id']}"
    led, pan = _customer(w)
    # Before any 26AS: the line waits for the file; no TAN yet either.
    done = _receive(
        accountant,
        w,
        [{"key": key, "amount": "1000.00", "tds": "22.80", "tds_section": "194Q"}],
        submit=True,
    )
    assert done.status_code == 201, done.json()
    got = report(accountant, w)
    [row] = got["results"]
    assert row["status"] == "no_tan" and row["tds"] == "22.80"
    assert got["summary"]["deducted"] == "22.80" and got["upload"] is None
    assert any(x["kind"] == "no_tan" for x in got["summary"]["watch"])

    # The 26AS has the customer's name: the upload gives it the TAN, then pairs the line.
    text = form_26as(
        pan or "ABCDE1234F",
        TODAY.year if TODAY.month >= 4 else TODAY.year - 1,
        led.party.name.upper(),
        TAN,
        [("194Q", TODAY, "1000.00", "22.80", "F"), ("194Q", TODAY, "500.00", "5.00", "U")],
    )
    if not pan:
        text = text.replace("ABCDE1234F", "")
    # Only the Accounts role uploads.
    assert send(seller, w, text).status_code == 403
    up = send(accountant, w, text)
    assert up.status_code == 201, up.json()
    assert up.json()["lines"] == 2 and up.json()["tans_filled"] == [led.party.name]
    with use_tenant(w["tenant"]):
        led.party.refresh_from_db()
        assert led.party.tan == TAN
        assert Form26asLine.objects.filter(tan="MUMS11111A").count() == 0  # Part II left out

    got = report(accountant, w)
    by = {r["status"]: r for r in got["results"]}
    assert by["matched"]["as_tds"] == "22.80" and by["matched"]["tan"] == TAN
    assert by["not_in_books"]["as_tds"] == "5.00" and by["not_in_books"]["tds"] is None
    s = got["summary"]
    assert (s["deducted"], s["in_26as"], s["not_in_26as"], s["claimable"]) == (
        "22.80",
        "22.80",
        "0.00",
        "22.80",
    )
    kinds = {x["kind"] for x in s["watch"]}
    assert "not_in_books" in kinds and "no_tan" not in kinds
    assert next(q for q in s["by_quarter"] if q["now"])["deducted"] == "22.80"
    assert report(accountant, w, show="missing")["count"] == 0
    assert report(accountant, w, show="not_in_books")["count"] == 1

    # A second receipt whose TDS differs from what the customer reported.
    more = _receive(
        accountant,
        w,
        [{"key": key, "amount": "100.00", "tds": "9.00", "tds_section": "194Q"}],
        submit=True,
    )
    assert more.status_code == 201, more.json()
    got = report(accountant, w)
    statuses = sorted(r["status"] for r in got["results"])
    assert statuses == ["differs", "matched"]
    assert got["summary"]["not_in_26as"] == "9.00"

    # A new upload for the year replaces the old lines; a zip works too.
    box = io.BytesIO()
    with zipfile.ZipFile(box, "w") as z:
        z.writestr(
            "ABCDE1234F-2026.txt",
            text.replace("^500.00^5.00^5.00", "^900.00^9.00^9.00").replace("^U^", "^F^"),
        )
    assert send(accountant, w, box.getvalue(), name="26AS.zip").status_code == 201
    got = report(accountant, w)
    assert sorted(r["status"] for r in got["results"]) == ["matched", "matched"]
    assert got["summary"]["claimable"] == "31.80"

    bad = send(accountant, w, "nothing like a 26AS")
    assert bad.status_code == 400 and "Form 26AS" in str(bad.json())
    pdf = call(accountant, "get", f"companies/{w['company']}/tds-deducted-by-customers/pdf/")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"


def test_the_customer_tan_is_kept_on_the_party(sold, accountant, owner):
    w = sold
    got = call(owner, "get", f"ledgers/{w['customer']}/")
    assert got.status_code == 200, got.json()
    party = got.json()["party"]
    assert party["tan"] == ""
    saved = call(
        owner, "patch", f"ledgers/{w['customer']}/", {"party": {**party, "tan": "dELD12345E"}}
    )
    assert saved.status_code == 200, saved.json()
    assert saved.json()["party"]["tan"] == TAN
    bad = call(owner, "patch", f"ledgers/{w['customer']}/", {"party": {**party, "tan": "12345"}})
    assert bad.status_code == 400 and "TAN" in str(bad.json())
