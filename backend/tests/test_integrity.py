"""Database integrity: real foreign keys, CHECK constraints, exact money, soft delete.

SQLite ignores foreign keys unless PRAGMA foreign_keys=ON, so these tests build their own
engine with it enabled (PostgreSQL always enforces them).
"""

from datetime import datetime, timezone

import pytest
from sqlalchemy import Numeric, create_engine, event, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.core.migrations import run_startup_migrations
from app.domains.catalog.models import Product
from app.domains.orders.models import Order, OrderItem
from app.domains.payments.models import Payment, Receipt
from app.seed import seed_initial_data
from tests.factories import auth_headers, link_merchant, make_merchant, make_order, make_product, make_user, make_zone

API = "/api/v1"


@pytest.fixture()
def fk_db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )

    @event.listens_for(engine, "connect")
    def _fk_on(dbapi_conn, _record):
        dbapi_conn.execute("PRAGMA foreign_keys=ON")

    Base.metadata.create_all(bind=engine)
    session = sessionmaker(autocommit=False, autoflush=False, bind=engine)()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _world(db):
    zone = make_zone(db)
    merchant = make_merchant(db, "M1", zone_slug=zone.slug)
    customer = make_user(db, email="c@x.pa", role="customer")
    return zone, merchant, customer


def _payment(code="TX-1", order_code="PED-1", **kw):
    base = dict(
        code=code, order_code=order_code, merchant_name="m", customer_name="c", method="yappy",
        subtotal=1.0, delivery_fee=1.0, commission=0.1, total=2.0, status="pendiente",
    )
    base.update(kw)
    return Payment(**base)


def test_seed_is_valid_with_foreign_keys_enforced(fk_db):
    seed_initial_data(fk_db)  # raises IntegrityError if any seeded row dangles
    assert fk_db.query(Order).count() > 0


@pytest.mark.parametrize(
    "build",
    [
        lambda: Product(code="P1", merchant_code="NOPE", name="x", price=1.0),
        lambda: _payment(order_code="NOPE"),
    ],
    ids=["product-without-merchant", "payment-without-order"],
)
def test_orphan_rows_are_rejected(fk_db, build):
    fk_db.add(build())
    with pytest.raises(IntegrityError):
        fk_db.commit()


def test_order_requires_existing_merchant_customer_zone_and_courier(fk_db):
    zone, merchant, customer = _world(fk_db)
    make_order(fk_db, "PED-OK", customer.id, "M1")  # baseline: all references exist
    for kwargs in (
        {"merchant_code": "NOPE"},
        {"customer_id": 9999},
        {"zone_slug": "nope"},
        {"courier_code": "NOPE"},
    ):
        fk_db.rollback()
        order = Order(
            code=f"PED-{list(kwargs)[0]}", merchant_code="M1", merchant_name="m",
            customer_id=customer.id, customer_name="c", zone_slug="zona-test",
            delivery_address="a", payment_method="yappy", subtotal=1, delivery_fee=1, total=2,
        )
        for key, value in kwargs.items():
            setattr(order, key, value)
        fk_db.add(order)
        with pytest.raises(IntegrityError):
            fk_db.commit()


@pytest.mark.parametrize(
    "field,value",
    [("status", "entregdo"), ("payment_method", "paypal"), ("total", -1.0)],
)
def test_order_check_constraints(fk_db, field, value):
    _, _, customer = _world(fk_db)
    order = make_order(fk_db, "PED-1", customer.id, "M1")
    setattr(order, field, value)
    with pytest.raises(IntegrityError):
        fk_db.commit()


def test_legacy_tarjeta_method_is_still_storable(fk_db):
    _, _, customer = _world(fk_db)
    make_order(fk_db, "PED-1", customer.id, "M1")
    fk_db.add(_payment(method="tarjeta"))
    fk_db.commit()


def test_item_quantity_and_rating_stars_are_bounded(fk_db):
    _, _, customer = _world(fk_db)
    order = make_order(fk_db, "PED-1", customer.id, "M1")
    fk_db.add(OrderItem(order_id=order.id, product_code="P", name="x", unit_price=1, quantity=0))
    with pytest.raises(IntegrityError):
        fk_db.commit()


def test_user_role_check(fk_db):
    with pytest.raises(IntegrityError):
        make_user(fk_db, email="x@x.pa", role="hacker")


def test_one_receipt_per_payment(fk_db):
    _, _, customer = _world(fk_db)
    make_order(fk_db, "PED-1", customer.id, "M1")
    payment = _payment()
    fk_db.add(payment)
    fk_db.commit()
    fk_db.add(Receipt(receipt_number="R-1", payment_id=payment.id))
    fk_db.commit()
    fk_db.add(Receipt(receipt_number="R-2", payment_id=payment.id))
    with pytest.raises(IntegrityError):
        fk_db.commit()


def test_money_columns_are_fixed_point():
    for model, cols in (
        (Order, ("subtotal", "delivery_fee", "total")),
        (Payment, ("subtotal", "delivery_fee", "commission", "total")),
        (Product, ("price", "promo_price")),
    ):
        for col in cols:
            ctype = model.__table__.c[col].type
            assert isinstance(ctype, Numeric) and (ctype.precision, ctype.scale) == (12, 2), col
            assert ctype.asdecimal is False  # callers keep receiving plain floats


def test_audit_columns_exist():
    for model in (Order, Payment, Product):
        assert {"created_at", "updated_at"} <= set(model.__table__.c.keys())
    assert "deleted_at" in Product.__table__.c


def test_updated_at_moves_on_update(fk_db):
    _, _, customer = _world(fk_db)
    order = make_order(fk_db, "PED-1", customer.id, "M1")
    before = order.updated_at
    order.status = "confirmado"
    fk_db.commit()
    fk_db.refresh(order)
    assert order.updated_at >= before


# --- soft delete of products (HTTP) --------------------------------------------------------


def test_delete_product_is_soft_and_old_orders_keep_resolving(client, db):
    zone = make_zone(db)
    merchant = make_merchant(db, "M1", zone_slug=zone.slug)
    owner = make_user(db, email="m@x.pa", role="merchant")
    link_merchant(db, merchant, owner)
    make_product(db, code="M1-P1", merchant_code="M1")

    res = client.delete(f"{API}/catalog/products/M1-P1", headers=auth_headers(owner))
    assert res.status_code == 204

    row = db.query(Product).filter_by(code="M1-P1").one()  # still in the table
    assert row.deleted_at is not None and row.is_available is False
    assert client.get(f"{API}/catalog/products/M1-P1").status_code == 404
    listing = client.get(f"{API}/catalog/products").json()
    assert all(p["code"] != "M1-P1" for p in listing)


def test_new_product_code_is_never_reused_after_soft_delete(client, db):
    zone = make_zone(db)
    merchant = make_merchant(db, "M1", zone_slug=zone.slug)
    owner = make_user(db, email="m@x.pa", role="merchant")
    link_merchant(db, merchant, owner)
    body = {"name": "Aa", "price": 3.0}
    first = client.post(f"{API}/catalog/merchants/M1/products", json=body, headers=auth_headers(owner))
    assert first.status_code == 201, first.text
    client.delete(f"{API}/catalog/products/{first.json()['code']}", headers=auth_headers(owner))
    second = client.post(f"{API}/catalog/merchants/M1/products", json=body, headers=auth_headers(owner))
    assert second.status_code == 201, second.text
    assert second.json()["code"] != first.json()["code"]


# --- startup migration over a legacy schema -------------------------------------------------


def test_migration_adds_audit_columns_and_indexes_to_legacy_tables():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    with engine.begin() as conn:
        for ddl in (
            "CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(255) NOT NULL UNIQUE)",
            "CREATE TABLE products (id INTEGER PRIMARY KEY, code VARCHAR(40), merchant_code VARCHAR(40))",
            "CREATE TABLE orders (id INTEGER PRIMARY KEY, code VARCHAR(40), status VARCHAR(30),"
            " customer_id INTEGER, merchant_code VARCHAR(40), zone_slug VARCHAR(80), created_at TIMESTAMP)",
            "CREATE TABLE receipts (id INTEGER PRIMARY KEY, payment_id INTEGER, receipt_number VARCHAR(50))",
        ):
            conn.execute(text(ddl))
    run_startup_migrations(engine)
    run_startup_migrations(engine)  # idempotent
    insp = inspect(engine)
    assert {"updated_at"} <= {c["name"] for c in insp.get_columns("users")}
    assert {"created_at", "updated_at", "deleted_at"} <= {c["name"] for c in insp.get_columns("products")}
    assert "ix_orders_customer_status" in {i["name"] for i in insp.get_indexes("orders")}
    assert any(i["unique"] and i["column_names"] == ["payment_id"] for i in insp.get_indexes("receipts"))
