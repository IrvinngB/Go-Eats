from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class AffiliationRequest(Base):
    """A customer's request to become a merchant or a courier (RF-18).

    Approving it creates the merchant/courier, links it to the user and promotes the role.
    """

    __tablename__ = "affiliation_requests"
    __table_args__ = (
        CheckConstraint("kind IN ('merchant','courier')", name="ck_affiliation_kind"),
        CheckConstraint(
            "status IN ('pendiente','aprobada','rechazada')", name="ck_affiliation_status"
        ),
        # At most one open request per user (partial unique index: SQLite and PostgreSQL).
        Index(
            "ix_affiliation_one_open_per_user",
            "user_id",
            unique=True,
            sqlite_where=text("status = 'pendiente'"),
            postgresql_where=text("status = 'pendiente'"),
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id"), index=True, nullable=False
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    business_name: Mapped[str] = mapped_column(String(150), nullable=False)
    category_type: Mapped[str | None] = mapped_column(String(120), nullable=True)
    zone_slug: Mapped[str] = mapped_column(ForeignKey("zones.slug"), nullable=False)
    phone: Mapped[str] = mapped_column(String(40), default="", nullable=False)
    description: Mapped[str] = mapped_column(Text, default="", nullable=False)
    vehicle: Mapped[str | None] = mapped_column(String(60), nullable=True)
    status: Mapped[str] = mapped_column(
        String(20), default="pendiente", index=True, nullable=False
    )
    admin_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    entity_code: Mapped[str | None] = mapped_column(String(40), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    resolved_by: Mapped[int | None] = mapped_column(ForeignKey("users.id"), nullable=True)
