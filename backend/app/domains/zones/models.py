from sqlalchemy import Boolean, Float, Integer, String

from app.core.types import Money
from sqlalchemy.orm import Mapped, mapped_column
from app.core.database import Base


class Zone(Base):
    __tablename__ = "zones"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    slug: Mapped[str] = mapped_column(String(80), unique=True, index=True, nullable=False)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    delivery_fee: Mapped[float] = mapped_column(Money, nullable=False)
    distance_km: Mapped[float] = mapped_column(Float, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
