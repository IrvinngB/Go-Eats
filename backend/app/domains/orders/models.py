from datetime import datetime, timezone
from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, select
from sqlalchemy.orm import Mapped, column_property, mapped_column, relationship
from app.core.database import Base
from app.core.types import Money
from app.domains.payments.models import Payment


class Order(Base):
    """Order entity with frozen pricing and delivery address snapshots (Section 3.4)."""

    __tablename__ = "orders"
    # One order per (customer, Idempotency-Key). NULL keys never collide (SQLite and PG).
    __table_args__ = (
        Index("ix_orders_customer_idempotency", "customer_id", "idempotency_key", unique=True),
        Index("ix_orders_customer_status", "customer_id", "status"),
        Index("ix_orders_merchant_status_created", "merchant_code", "status", "created_at"),
        Index("ix_orders_created_at", "created_at"),
        CheckConstraint("status IN ('pendiente','confirmado','en_preparacion','listo_para_recoger','en_camino','entregado','rechazado','cancelado')", name="ck_orders_status"),
        CheckConstraint("payment_method IN ('contr_entrega','yappy','tarjeta')", name="ck_orders_payment_method"),
        CheckConstraint("subtotal >= 0 AND delivery_fee >= 0 AND total >= 0", name="ck_orders_amounts"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    code: Mapped[str] = mapped_column(String(40), unique=True, index=True, nullable=False)
    merchant_code: Mapped[str] = mapped_column(
        String(40), ForeignKey("merchants.code"), index=True, nullable=False
    )
    merchant_name: Mapped[str] = mapped_column(String(150), nullable=False)
    customer_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id"), index=True, nullable=False
    )
    customer_name: Mapped[str] = mapped_column(String(150), nullable=False)
    customer_phone: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    zone_slug: Mapped[str] = mapped_column(
        String(80), ForeignKey("zones.slug"), index=True, nullable=False
    )
    delivery_address: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    delivery_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)
    payment_method: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(40), default="pendiente", index=True, nullable=False)
    courier_code: Mapped[str | None] = mapped_column(
        String(40), ForeignKey("couriers.code"), index=True, nullable=True
    )
    cancellation_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    idempotency_key: Mapped[str | None] = mapped_column(String(64), nullable=True)
    subtotal: Mapped[float] = mapped_column(Money, nullable=False)
    delivery_fee: Mapped[float] = mapped_column(Money, nullable=False)
    total: Mapped[float] = mapped_column(Money, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    items: Mapped[list["OrderItem"]] = relationship(
        "OrderItem", back_populates="order", cascade="all, delete-orphan"
    )
    rating: Mapped["OrderRating | None"] = relationship(
        "OrderRating", back_populates="order", uselist=False, cascade="all, delete-orphan"
    )


# Read-only: status of the order's latest payment (None while unpaid). Legacy rows read as-is.
Order.payment_status = column_property(
    select(Payment.status)
    .where(Payment.order_code == Order.code)
    .order_by(Payment.id.desc())
    .limit(1)
    .correlate_except(Payment)
    .scalar_subquery(),
    deferred=False,
)


class OrderItem(Base):
    """Frozen line item snapshot with historical unit_price (Section 3.4)."""

    __tablename__ = "order_items"
    __table_args__ = (
        CheckConstraint("quantity >= 1", name="ck_order_items_quantity"),
        CheckConstraint("unit_price >= 0", name="ck_order_items_unit_price"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    order_id: Mapped[int] = mapped_column(ForeignKey("orders.id"), nullable=False, index=True)
    product_code: Mapped[str] = mapped_column(String(40), nullable=False)
    name: Mapped[str] = mapped_column(String(150), nullable=False)
    unit_price: Mapped[float] = mapped_column(Money, nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    notes: Mapped[str] = mapped_column(Text, default="", nullable=False)

    order: Mapped["Order"] = relationship("Order", back_populates="items")


class OrderStatusHistory(Base):
    """Append-only order state transition audit table (Section 3.3 & 3.4)."""

    __tablename__ = "order_status_history"
    __table_args__ = (
        CheckConstraint("new_status IN ('pendiente','confirmado','en_preparacion','listo_para_recoger','en_camino','entregado','rechazado','cancelado')", name="ck_order_history_new_status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    order_code: Mapped[str] = mapped_column(
        String(40), ForeignKey("orders.code"), index=True, nullable=False
    )
    previous_status: Mapped[str | None] = mapped_column(String(40), nullable=True)
    new_status: Mapped[str] = mapped_column(String(40), nullable=False)
    actor: Mapped[str] = mapped_column(String(120), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )


class OrderRating(Base):
    """Customer rating for merchant service and courier attention (RF-20)."""

    __tablename__ = "order_ratings"
    __table_args__ = (
        CheckConstraint("merchant_stars BETWEEN 1 AND 5", name="ck_order_ratings_merchant"),
        CheckConstraint("courier_stars BETWEEN 1 AND 5", name="ck_order_ratings_courier"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    order_id: Mapped[int] = mapped_column(
        ForeignKey("orders.id"), unique=True, nullable=False, index=True
    )
    merchant_stars: Mapped[int] = mapped_column(Integer, nullable=False)
    courier_stars: Mapped[int] = mapped_column(Integer, nullable=False)
    comment: Mapped[str] = mapped_column(Text, default="", nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        nullable=False,
    )

    order: Mapped["Order"] = relationship("Order", back_populates="rating")
