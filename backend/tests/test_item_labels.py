"""Origins and Certifications (Sidharth, 2026-12-24): two shared name lists; an
item picks one origin and ticks any certifications, for reports."""

import io

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from openpyxl import Workbook, load_workbook

from accounts.models import Role, User
from audit.models import AuditEntry
from tenancy.context import use_tenant

pytestmark = [pytest.mark.django_db(databases="__all__"), pytest.mark.usefixtures("hsn_list")]

HOST = "alpha.localhost"
STARTING = ["EU Organic", "Fairtrade", "NOP Organic", "NPOP Organic", "Rainforest Alliance"]


def _client(alpha, email, role):
    with use_tenant(alpha):
        user = User.objects.create_user(email, full_name=email.split("@")[0])
        user.roles.set(Role.objects.filter(code=role))
        client = Client()
        client.force_login(user)
    return client


@pytest.fixture
def owner(alpha):
    return _client(alpha, "owner@x.in", "owner")


@pytest.fixture
def viewer(alpha):
    return _client(alpha, "view@x.in", "viewer")


def call(client, method, path, data=None):
    kwargs = {"HTTP_HOST": HOST}
    if data is not None:
        kwargs.update(data=data, content_type="application/json")
    return getattr(client, method)(f"/api/v1/{path}", **kwargs)


def certs(client) -> dict[str, int]:
    return {c["name"]: c["id"] for c in call(client, "get", "certifications/").json()}


def new_item(client, name, **extra):
    kg = next(u["id"] for u in call(client, "get", "units/").json() if u["name"] == "Kilogram")
    brands = call(client, "get", "brands/").json()
    if not brands:
        brands = [call(client, "post", "brands/", {"name": "Apurvam"}).json()]
    body = {"name": name, "stock_unit": kg, "brand": brands[0]["id"], "hsn": "0902", **extra}
    return call(client, "post", "items/", body)


def test_the_five_certifications_are_there_to_start(owner):
    assert sorted(certs(owner)) == STARTING


def test_origins_are_a_plain_shared_list(owner, viewer):
    made = call(owner, "post", "origins/", {"name": "  darjeeling "})
    assert made.status_code == 201, made.json()
    assert made.json()["name"] == "darjeeling"
    again = call(owner, "post", "origins/", {"name": "DARJEELING"})
    assert again.status_code == 400
    assert 'already an origin named "darjeeling"' in str(again.json())
    pk = made.json()["id"]
    renamed = call(owner, "patch", f"origins/{pk}/", {"name": "Darjeeling", "is_active": False})
    assert (renamed.json()["name"], renamed.json()["is_active"]) == ("Darjeeling", False)
    assert call(viewer, "get", "origins/").status_code == 200
    assert call(viewer, "post", "origins/", {"name": "Assam"}).status_code == 403
    assert call(viewer, "post", "certifications/", {"name": "Halal"}).status_code == 403
    dup = call(owner, "post", "certifications/", {"name": "fairtrade"})
    assert 'already a certification named "Fairtrade"' in str(dup.json())


def test_an_item_carries_an_origin_and_its_certifications(owner, alpha):
    origin = call(owner, "post", "origins/", {"name": "Darjeeling"}).json()
    have = certs(owner)
    made = new_item(
        owner,
        "Darjeeling FTGFOP1",
        origin=origin["id"],
        certifications=[have["NPOP Organic"], have["Fairtrade"], have["EU Organic"]],
    )
    assert made.status_code == 201, made.json()
    item = made.json()
    assert item["origin_name"] == "Darjeeling"
    assert item["certification_names"] == ["EU Organic", "Fairtrade", "NPOP Organic"]
    counts = {c["name"]: c["item_count"] for c in call(owner, "get", "certifications/").json()}
    assert counts["Fairtrade"] == 1 and counts["NOP Organic"] == 0
    assert call(owner, "get", "origins/").json()[0]["item_count"] == 1

    # A certification is won or lost: the ticks change freely; a save without them keeps them.
    kept = call(owner, "patch", f"items/{item['id']}/", {"notes": "Second flush"})
    assert kept.json()["certification_names"] == ["EU Organic", "Fairtrade", "NPOP Organic"]
    changed = call(
        owner,
        "patch",
        f"items/{item['id']}/",
        {"certifications": [have["NOP Organic"]], "origin": None},
    )
    assert changed.status_code == 200, changed.json()
    assert changed.json()["certification_names"] == ["NOP Organic"]
    # Teas have an origin; every other item reads "Not Applicable" (Sidharth, 2026-12-24).
    assert changed.json()["origin_name"] == "Not Applicable"

    # Activity shows the ticks, as it shows the units.
    with use_tenant(alpha):
        logged = AuditEntry.objects.filter(record_type="item", record_id=item["id"]).order_by("pk")
        changes = [(c["label"], c["old"], c["new"]) for e in logged for c in e.changes]
    assert ("Certifications", None, "EU Organic, Fairtrade, NPOP Organic") in changes, changes
    assert ("Certifications", "EU Organic, Fairtrade, NPOP Organic", "NOP Organic") in changes


def test_disabled_ones_are_kept_where_ticked_but_not_newly_picked(owner):
    have = certs(owner)
    item = new_item(owner, "Assam CTC", certifications=[have["Fairtrade"]]).json()
    call(owner, "patch", f"certifications/{have['Fairtrade']}/", {"is_active": False})
    call(owner, "patch", f"certifications/{have['NOP Organic']}/", {"is_active": False})
    path = f"items/{item['id']}/"
    kept = call(owner, "patch", path, {"certifications": [have["Fairtrade"], have["EU Organic"]]})
    assert kept.status_code == 200, kept.json()
    refused = call(owner, "patch", path, {"certifications": [have["NOP Organic"]]})
    assert refused.status_code == 400 and "NOP Organic is disabled" in str(refused.json())
    old = call(owner, "post", "origins/", {"name": "Dooars"}).json()
    call(owner, "patch", f"origins/{old['id']}/", {"is_active": False})
    bad = call(owner, "patch", path, {"origin": old["id"]})
    assert bad.status_code == 400 and "Dooars is disabled" in str(bad.json())


def test_the_items_list_searches_and_sorts_by_them(owner):
    have = certs(owner)
    darj = call(owner, "post", "origins/", {"name": "Darjeeling"}).json()["id"]
    assam = call(owner, "post", "origins/", {"name": "Assam"}).json()["id"]
    new_item(owner, "Tea A", origin=darj, certifications=[have["EU Organic"], have["Fairtrade"]])
    new_item(owner, "Tea B", origin=assam, certifications=[have["Fairtrade"]])
    plain = new_item(owner, "Tea C").json()
    assert plain["origin_name"] == "Not Applicable"

    def names(**params):
        query = "&".join(f"{k}={v}" for k, v in {"page": 1, **params}.items())
        return [i["name"] for i in call(owner, "get", f"items/?{query}").json()["results"]]

    assert names(origin="darj") == ["Tea A"]
    assert sorted(names(certifications="fairtrade")) == ["Tea A", "Tea B"]
    assert names(certifications="eu+organic") == ["Tea A"]
    assert names(sort="origin") == ["Tea B", "Tea A", "Tea C"]
    assert names(origin="not+applicable") == ["Tea C"]
    listed = call(owner, "get", "items/?page=1&name=tea+a").json()["results"][0]
    assert listed["certification_names"] == ["EU Organic", "Fairtrade"]


def _book(rows) -> bytes:
    wb = Workbook()
    for row in rows:
        wb.active.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_excel_carries_origin_and_certifications_by_name(owner):
    call(owner, "post", "item-groups/", {"name": "Tea"})
    call(owner, "post", "brands/", {"name": "Apurvam"})
    call(owner, "post", "origins/", {"name": "Nilgiri"})
    head = [
        "Name",
        "Type",
        "Item group",
        "Default unit (stock unit)",
        "HSN",
        "Brand",
        "Origin",
        "Certifications",
    ]
    row = ["Nilgiri Frost", "Goods", "Tea", "Kg", "0902", "Apurvam"]
    row += ["nilgiri", "fairtrade, EU organic"]

    def send(rows, commit):
        return owner.post(
            "/api/v1/exchange/items/import/",
            {"file": SimpleUploadedFile("f.xlsx", _book(rows)), "commit": "1" if commit else "0"},
            HTTP_HOST=HOST,
        ).json()

    out = send([head, row], True)
    assert out["saved"] is True, out
    item = call(owner, "get", "items/?page=1&name=frost").json()["results"][0]
    assert item["origin_name"] == "Nilgiri"
    assert item["certification_names"] == ["EU Organic", "Fairtrade"]

    res = owner.get("/api/v1/exchange/items/?as=xlsx", HTTP_HOST=HOST)
    got = [list(r) for r in load_workbook(io.BytesIO(res.content)).worksheets[0].values]
    assert got[1][got[0].index("Certifications")] == "EU Organic, Fairtrade"
    assert got[1][got[0].index("Origin")] == "Nilgiri"

    bad = send([head, ["Other", "Goods", "Tea", "Kg", "0902", "Apurvam", "", "Halal"]], False)
    assert "there is no certification called 'Halal'" in str(bad["errors"]), bad
