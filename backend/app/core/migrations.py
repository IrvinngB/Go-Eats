"""Idempotent, additive startup migrations (no Alembic versions exist).

Adds the user -> entity link columns, their unique indexes, backfills links by email and
rewrites legacy spaced order statuses to the canonical underscore spelling. Safe to run
on every startup and from several workers at once.
"""

import logging

from sqlalchemy import Connection, Engine, inspect, text
from sqlalchemy.exc import OperationalError, ProgrammingError

from app.shared.entity_links import ENTITY_LINKS

logger = logging.getLogger(__name__)

ADVISORY_LOCK_ID = 724001

# table -> (column, index name); table name is also the ENTITY_LINKS key
_LINKS = {
    "merchants": ("owner_user_id", "ix_merchants_owner_user_id"),
    "couriers": ("user_id", "ix_couriers_user_id"),
}


# Legacy (spaced, accented) -> canonical. Order of keys is irrelevant: no target is a source.
LEGACY_STATUS_MAP = {
    "en preparación": "en_preparacion",
    "listo para recoger": "listo_para_recoger",
    "en camino": "en_camino",
}

# table -> status columns holding order states
_STATUS_COLUMNS = {
    "orders": ("status",),
    "order_status_history": ("previous_status", "new_status"),
}


def _add_column(conn: Connection, table: str, column: str) -> None:
    columns = {c["name"] for c in inspect(conn).get_columns(table)}
    if column in columns:
        return
    try:
        with conn.begin_nested():  # savepoint: a failed DDL must not abort the outer tx on PG
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} INTEGER REFERENCES users(id)"))
    except (ProgrammingError, OperationalError) as exc:
        if "duplicate column" in str(exc).lower() or "already exists" in str(exc).lower():
            logger.warning("column %s.%s already added by another worker", table, column)
            return
        raise


# table -> [(column, SQL type)]: nullable plain columns for the delivery address feature
_PLAIN_COLUMNS = {
    "users": [("address", "TEXT"), ("lat", "FLOAT"), ("lng", "FLOAT")],
    "orders": [
        ("delivery_lat", "FLOAT"),
        ("delivery_lng", "FLOAT"),
        ("idempotency_key", "VARCHAR(64)"),
    ],
}

# Unique indexes over plain columns, created once their columns exist.
_PLAIN_INDEXES = {
    "orders": [("ix_orders_customer_idempotency", ("customer_id", "idempotency_key"))],
}


def _add_plain_column(conn: Connection, table: str, column: str, sqltype: str) -> None:
    """Add a nullable column without constraints; idempotent and tolerant of concurrent adds."""
    columns = {c["name"] for c in inspect(conn).get_columns(table)}
    if column in columns:
        return
    try:
        with conn.begin_nested():
            conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {sqltype}"))
    except (ProgrammingError, OperationalError) as exc:
        if "duplicate column" in str(exc).lower() or "already exists" in str(exc).lower():
            logger.warning("column %s.%s already added by another worker", table, column)
            return
        raise


def _backfill(conn: Connection, table: str, column: str, links: dict[str, str]) -> int:
    linked = 0
    for email, code in links.items():
        user_id = conn.execute(text("SELECT id FROM users WHERE email = :e"), {"e": email}).scalar()
        if user_id is None:
            continue
        taken = conn.execute(
            text(f"SELECT 1 FROM {table} WHERE {column} = :u"), {"u": user_id}
        ).first()
        if taken:
            continue
        result = conn.execute(
            text(f"UPDATE {table} SET {column} = :u WHERE code = :c AND {column} IS NULL"),
            {"u": user_id, "c": code},
        )
        linked += result.rowcount or 0
    return linked


def _rewrite_statuses(conn: Connection, tables: set[str]) -> int:
    """Rewrite legacy status strings. A plain UPDATE ... WHERE col = legacy is naturally
    idempotent (a second run matches nothing) and safe under the advisory lock."""
    inspector = inspect(conn)
    rewritten = 0
    for table, columns in _STATUS_COLUMNS.items():
        if table not in tables:
            continue
        present = {c["name"] for c in inspector.get_columns(table)}
        for column in columns:
            if column not in present:
                continue
            for legacy, canonical in LEGACY_STATUS_MAP.items():
                result = conn.execute(
                    text(f"UPDATE {table} SET {column} = :new WHERE {column} = :old"),
                    {"new": canonical, "old": legacy},
                )
                rewritten += result.rowcount or 0
    return rewritten


# --- Data-integrity hardening -------------------------------------------------------------

# Money columns stored as FLOAT before; converted to exact NUMERIC(12, 2).
_MONEY_COLUMNS = {
    "zones": ("delivery_fee",),
    "products": ("price", "promo_price"),
    "orders": ("subtotal", "delivery_fee", "total"),
    "order_items": ("unit_price",),
    "payments": ("subtotal", "delivery_fee", "commission", "total"),
}

# table -> [(column, SQL type)] audit columns. NOT NULL with a default only on PostgreSQL:
# SQLite cannot add a NOT NULL column with a non-constant default.
_AUDIT_COLUMNS = {
    "users": ("updated_at",),
    "orders": ("updated_at",),
    "payments": ("updated_at",),
    "merchants": ("created_at", "updated_at"),
    "couriers": ("created_at", "updated_at"),
    "products": ("created_at", "updated_at"),
}

# (table, column, referenced table, referenced column): logical references that used to be
# plain strings/ints. Added NOT VALID so legacy orphans never block a deploy.
_FOREIGN_KEYS = [
    ("products", "merchant_code", "merchants", "code"),
    ("merchants", "zone_slug", "zones", "slug"),
    ("couriers", "zone_slug", "zones", "slug"),
    ("orders", "merchant_code", "merchants", "code"),
    ("orders", "customer_id", "users", "id"),
    ("orders", "zone_slug", "zones", "slug"),
    ("orders", "courier_code", "couriers", "code"),
    ("order_status_history", "order_code", "orders", "code"),
    ("payments", "order_code", "orders", "code"),
    ("payment_status_history", "payment_code", "payments", "code"),
]

_ORDER_STATES = (
    "'pendiente','confirmado','en_preparacion','listo_para_recoger','en_camino',"
    "'entregado','rechazado','cancelado'"
)
# (table, constraint name, condition). 'tarjeta' is a legacy payment method still readable.
_CHECKS = [
    ("users", "ck_users_role", "role IN ('customer','merchant','courier','accountant','admin')"),
    ("orders", "ck_orders_status", f"status IN ({_ORDER_STATES})"),
    ("orders", "ck_orders_payment_method", "payment_method IN ('contr_entrega','yappy','tarjeta')"),
    ("orders", "ck_orders_amounts", "subtotal >= 0 AND delivery_fee >= 0 AND total >= 0"),
    ("order_items", "ck_order_items_quantity", "quantity >= 1"),
    ("order_items", "ck_order_items_unit_price", "unit_price >= 0"),
    ("order_status_history", "ck_order_history_new_status", f"new_status IN ({_ORDER_STATES})"),
    ("order_ratings", "ck_order_ratings_merchant", "merchant_stars BETWEEN 1 AND 5"),
    ("order_ratings", "ck_order_ratings_courier", "courier_stars BETWEEN 1 AND 5"),
    ("payments", "ck_payments_status", "status IN ('pagado','pendiente','fallido')"),
    ("payments", "ck_payments_method", "method IN ('contr_entrega','yappy','tarjeta')"),
    (
        "payments",
        "ck_payments_amounts",
        "subtotal >= 0 AND delivery_fee >= 0 AND commission >= 0 AND total >= 0",
    ),
    ("merchants", "ck_merchants_rating", "rating BETWEEN 0 AND 5"),
    ("couriers", "ck_couriers_rating", "rating BETWEEN 0 AND 5"),
]

_HARDENING_INDEXES = [
    ("ix_orders_customer_status", "orders", "customer_id, status"),
    ("ix_orders_merchant_status_created", "orders", "merchant_code, status, created_at"),
    ("ix_orders_created_at", "orders", "created_at"),
    ("ix_orders_zone_slug", "orders", "zone_slug"),
]


def _try(conn: Connection, sql: str, what: str) -> bool:
    """Run one DDL statement in a savepoint; a failure is logged, never fatal at startup."""
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
        return True
    except Exception as exc:  # noqa: BLE001 - DDL must never abort startup
        logger.warning("migration: %s skipped (%s)", what, str(exc).splitlines()[0][:160])
        return False


def _harden_schema(conn: Connection, tables: set[str]) -> None:
    inspector = inspect(conn)
    postgres = conn.dialect.name == "postgresql"

    for table, columns in _AUDIT_COLUMNS.items():
        if table not in tables:
            continue
        present = {c["name"] for c in inspector.get_columns(table)}
        for column in columns:
            if column in present:
                continue
            ddl = (
                f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS {column} "
                "TIMESTAMPTZ NOT NULL DEFAULT NOW()"
                if postgres
                else f"ALTER TABLE {table} ADD COLUMN {column} TIMESTAMP"
            )
            _try(conn, ddl, f"add {table}.{column}")
    if "products" in tables:
        present = {c["name"] for c in inspector.get_columns("products")}
        if "deleted_at" not in present:
            _try(
                conn,
                "ALTER TABLE products ADD COLUMN deleted_at "
                + ("TIMESTAMPTZ" if postgres else "TIMESTAMP"),
                "add products.deleted_at",
            )

    for name, table, columns in _HARDENING_INDEXES:
        if table not in tables:
            continue
        needed = {c.strip() for c in columns.split(",")}
        if needed <= {c["name"] for c in inspector.get_columns(table)}:
            _try(conn, f"CREATE INDEX IF NOT EXISTS {name} ON {table} ({columns})", f"index {name}")

    if "receipts" in tables:
        unique_cols = [
            ix["column_names"] for ix in inspector.get_indexes("receipts") if ix.get("unique")
        ]
        if ["payment_id"] not in unique_cols:
            _try(
                conn,
                "CREATE UNIQUE INDEX IF NOT EXISTS ix_receipts_payment_id_unique "
                "ON receipts (payment_id)",
                "unique receipts.payment_id",
            )

    if not postgres:
        return  # SQLite cannot ALTER constraints/types; fresh databases get them from the models.

    for table, columns in _MONEY_COLUMNS.items():
        if table not in tables:
            continue
        for col in inspector.get_columns(table):
            if col["name"] in columns and "NUMERIC" not in str(col["type"]).upper():
                _try(
                    conn,
                    f"ALTER TABLE {table} ALTER COLUMN {col['name']} "
                    f"TYPE NUMERIC(12, 2) USING ROUND({col['name']}::numeric, 2)",
                    f"money {table}.{col['name']}",
                )

    for table, column, ref_table, ref_column in _FOREIGN_KEYS:
        if table not in tables or ref_table not in tables:
            continue
        if any(column in fk["constrained_columns"] for fk in inspector.get_foreign_keys(table)):
            continue
        name = f"fk_{table}_{column}"
        if _try(
            conn,
            f"ALTER TABLE {table} ADD CONSTRAINT {name} FOREIGN KEY ({column}) "
            f"REFERENCES {ref_table} ({ref_column}) NOT VALID",
            f"fk {name}",
        ):
            _try(conn, f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}", f"validate {name} (orphans?)")

    for table, name, condition in _CHECKS:
        if table not in tables:
            continue
        if name in {c["name"] for c in inspector.get_check_constraints(table)}:
            continue
        if _try(
            conn,
            f"ALTER TABLE {table} ADD CONSTRAINT {name} CHECK ({condition}) NOT VALID",
            f"check {name}",
        ):
            _try(conn, f"ALTER TABLE {table} VALIDATE CONSTRAINT {name}", f"validate {name} (bad rows?)")


def run_startup_migrations(engine: Engine) -> None:
    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": ADVISORY_LOCK_ID})
        tables = set(inspect(conn).get_table_names())
        if "users" not in tables:
            return
        for table, (column, index_name) in _LINKS.items():
            if table not in tables:
                continue
            _add_column(conn, table, column)
            conn.execute(
                text(f"CREATE UNIQUE INDEX IF NOT EXISTS {index_name} ON {table} ({column})")
            )
            linked = _backfill(conn, table, column, ENTITY_LINKS[table])
            logger.info("migration: %s linked: %d", table, linked)
        for table, specs in _PLAIN_COLUMNS.items():
            if table not in tables:
                continue
            for column, sqltype in specs:
                _add_plain_column(conn, table, column, sqltype)
        for table, indexes in _PLAIN_INDEXES.items():
            if table not in tables:
                continue
            present = {c["name"] for c in inspect(conn).get_columns(table)}
            for index_name, columns in indexes:
                if not set(columns) <= present:  # partial legacy schema: nothing to index yet
                    continue
                conn.execute(
                    text(
                        f"CREATE UNIQUE INDEX IF NOT EXISTS {index_name} "
                        f"ON {table} ({', '.join(columns)})"
                    )
                )
        logger.info("migration: statuses rewritten: %d", _rewrite_statuses(conn, tables))
        _harden_schema(conn, tables)
