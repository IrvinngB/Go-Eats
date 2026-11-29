"""RF-18: a customer asks to become a merchant/courier; an admin approves or rejects."""

import pytest

from app.domains.delivery.models import Courier
from app.domains.merchants.models import Merchant
from app.domains.users.models import User
from tests.factories import auth_headers, make_courier, make_merchant, make_user, make_zone

API = "/api/v1/affiliations"
MERCHANT = {"kind": "merchant", "business_name": "Fonda Doña Rosa", "category_type": "Restaurante", "zone_slug": "zona-test", "phone": "6000-1111"}
COURIER = {"kind": "courier", "business_name": "Luis Pérez", "vehicle": "Moto", "zone_slug": "zona-test", "phone": "6000-2222"}


@pytest.fixture()
def world(db):
    make_zone(db)
    return {
        "customer": make_user(db, email="cli@x.pa", role="customer", full_name="Cliente Uno"),
        "other": make_user(db, email="otro@x.pa", role="customer", full_name="Otro"),
        "admin": make_user(db, email="adm@x.pa", role="admin", full_name="Admin"),
        "merchant_user": make_user(db, email="m@x.pa", role="merchant"),
    }


def _apply(client, user, body):
    return client.post(f"{API}/", json=body, headers=auth_headers(user))


def test_customer_submits_a_merchant_request(client, world):
    res = _apply(client, world["customer"], MERCHANT)
    assert res.status_code == 201, res.text
    data = res.json()
    assert data["status"] == "pendiente" and data["kind"] == "merchant"
    assert data["applicant_email"] == "cli@x.pa" and data["entity_code"] is None


@pytest.mark.parametrize(
    "patch",
    [
        {"category_type": None},  # merchant needs a category
        {"business_name": "x"},
        {"zone_slug": "no-existe"},
        {"kind": "courier"},  # courier needs a vehicle
        {"kind": "admin"},
    ],
)
def test_invalid_requests_are_rejected(client, world, patch):
    assert _apply(client, world["customer"], {**MERCHANT, **patch}).status_code == 422


def test_only_customers_can_apply(client, world):
    assert _apply(client, world["merchant_user"], MERCHANT).status_code == 403
    assert _apply(client, world["admin"], MERCHANT).status_code == 403
    assert client.post(f"{API}/", json=MERCHANT).status_code == 401


def test_only_one_open_request_per_user(client, world):
    assert _apply(client, world["customer"], MERCHANT).status_code == 201
    assert _apply(client, world["customer"], COURIER).status_code == 409
    assert _apply(client, world["other"], COURIER).status_code == 201  # others are unaffected


def test_applicant_sees_only_their_own_requests(client, world):
    _apply(client, world["customer"], MERCHANT)
    _apply(client, world["other"], COURIER)
    mine = client.get(f"{API}/me", headers=auth_headers(world["customer"])).json()
    assert [r["kind"] for r in mine] == ["merchant"]


def test_listing_and_resolving_is_admin_only(client, world):
    created = _apply(client, world["customer"], MERCHANT).json()
    for user in (world["customer"], world["merchant_user"]):
        h = auth_headers(user)
        assert client.get(f"{API}/", headers=h).status_code == 403
        assert client.post(f"{API}/{created['id']}/approve", headers=h).status_code == 403
        assert client.post(f"{API}/{created['id']}/reject", json={"reason": "no"}, headers=h).status_code == 403
    listing = client.get(f"{API}/?status=pendiente", headers=auth_headers(world["admin"]))
    assert [r["id"] for r in listing.json()] == [created["id"]]


def test_approving_a_merchant_creates_and_links_the_shop(client, db, world):
    req = _apply(client, world["customer"], MERCHANT).json()
    res = client.post(f"{API}/{req['id']}/approve", headers=auth_headers(world["admin"]))
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "aprobada" and res.json()["entity_code"] == "c1"

    merchant = db.query(Merchant).filter_by(code="c1").one()
    assert merchant.owner_user_id == world["customer"].id
    assert merchant.name == "Fonda Doña Rosa" and merchant.affiliation_status == "activo"
    assert merchant.is_open is False  # opens once the owner has a catalog
    db.refresh(world["customer"])
    assert world["customer"].role == "merchant"
    # With a fresh token (re-login) the new role can use its panel.
    assert client.get("/api/v1/merchants/mine", headers=auth_headers(world["customer"])).status_code == 200


def test_approving_a_courier_creates_and_links_the_courier(client, db, world):
    req = _apply(client, world["customer"], COURIER).json()
    res = client.post(f"{API}/{req['id']}/approve", headers=auth_headers(world["admin"]))
    assert res.json()["entity_code"] == "r1"
    courier = db.query(Courier).filter_by(code="r1").one()
    assert courier.user_id == world["customer"].id and courier.affiliation_status == "activo"
    db.refresh(world["customer"])
    assert world["customer"].role == "courier"


def test_new_codes_continue_after_existing_ones(client, db, world):
    make_merchant(db, code="c7", zone_slug="zona-test")
    make_courier(db, code="r3", zone_slug="zona-test")
    a = _apply(client, world["customer"], MERCHANT).json()
    b = _apply(client, world["other"], COURIER).json()
    h = auth_headers(world["admin"])
    assert client.post(f"{API}/{a['id']}/approve", headers=h).json()["entity_code"] == "c8"
    assert client.post(f"{API}/{b['id']}/approve", headers=h).json()["entity_code"] == "r4"


def test_a_request_can_only_be_resolved_once(client, db, world):
    req = _apply(client, world["customer"], MERCHANT).json()
    h = auth_headers(world["admin"])
    assert client.post(f"{API}/{req['id']}/approve", headers=h).status_code == 200
    assert client.post(f"{API}/{req['id']}/approve", headers=h).status_code == 409
    assert client.post(f"{API}/{req['id']}/reject", json={"reason": "tarde"}, headers=h).status_code == 409
    assert db.query(Merchant).count() == 1  # no duplicate shop
    assert client.post(f"{API}/9999/approve", headers=h).status_code == 404


def test_reject_needs_a_reason_and_keeps_the_user_a_customer(client, db, world):
    req = _apply(client, world["customer"], MERCHANT).json()
    h = auth_headers(world["admin"])
    assert client.post(f"{API}/{req['id']}/reject", json={}, headers=h).status_code == 422
    res = client.post(f"{API}/{req['id']}/reject", json={"reason": "Faltan datos del local"}, headers=h)
    assert res.status_code == 200 and res.json()["status"] == "rechazada"
    assert res.json()["admin_note"] == "Faltan datos del local"
    db.refresh(world["customer"])
    assert world["customer"].role == "customer" and db.query(Merchant).count() == 0
    # After a rejection the user may apply again.
    assert _apply(client, world["customer"], COURIER).status_code == 201


def test_suspended_applicant_cannot_apply(client, db, world):
    user = db.get(User, world["customer"].id)
    headers = auth_headers(user)
    user.is_active = False
    db.commit()
    assert client.post(f"{API}/", json=MERCHANT, headers=headers).status_code in (401, 403)
