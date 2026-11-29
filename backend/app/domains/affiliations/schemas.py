from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Kind = Literal["merchant", "courier"]
Status = Literal["pendiente", "aprobada", "rechazada"]


class AffiliationCreate(BaseModel):
    kind: Kind
    business_name: str = Field(..., min_length=2, max_length=150)
    zone_slug: str = Field(..., min_length=1, max_length=80)
    phone: str = Field(default="", max_length=40)
    description: str = Field(default="", max_length=500)
    category_type: str | None = Field(default=None, max_length=120)  # merchants
    vehicle: str | None = Field(default=None, max_length=60)  # couriers

    @model_validator(mode="after")
    def require_kind_fields(self) -> "AffiliationCreate":
        if self.kind == "merchant" and not (self.category_type or "").strip():
            raise ValueError("category_type is required for a merchant")
        if self.kind == "courier" and not (self.vehicle or "").strip():
            raise ValueError("vehicle is required for a courier")
        return self


class AffiliationReject(BaseModel):
    reason: str = Field(..., min_length=3, max_length=500)


class AffiliationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    applicant_name: str
    applicant_email: str
    kind: Kind
    business_name: str
    category_type: str | None
    zone_slug: str
    phone: str
    description: str
    vehicle: str | None
    status: Status
    admin_note: str | None
    entity_code: str | None
    created_at: datetime
    resolved_at: datetime | None
