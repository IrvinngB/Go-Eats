from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.rbac import CurrentUser, UserRole
from app.domains.affiliations.models import AffiliationRequest
from app.domains.affiliations.schemas import AffiliationCreate, AffiliationRead
from app.domains.delivery.models import Courier
from app.domains.merchants.models import Merchant
from app.domains.users.models import User
from app.domains.zones.models import Zone
from app.shared.audit import record_audit_event
from app.shared.codes import CodeGenerationError, next_code

MAX_CODE_ATTEMPTS = 3


def _to_read(request: AffiliationRequest, user: User) -> AffiliationRead:
    return AffiliationRead.model_validate(
        {
            **{c.name: getattr(request, c.name) for c in request.__table__.columns},
            "applicant_name": user.full_name,
            "applicant_email": user.email,
        }
    )


class AffiliationService:
    def __init__(self, db: Session) -> None:
        self.db = db

    # ---- applicant -------------------------------------------------------------------

    def create(self, current: CurrentUser, payload: AffiliationCreate) -> AffiliationRead:
        user = self.db.get(User, current.user_id)
        if user is None or user.role != UserRole.CUSTOMER.value:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "Only customer accounts can request an affiliation."
            )
        zone = self.db.scalars(select(Zone).where(Zone.slug == payload.zone_slug)).first()
        if zone is None or not zone.is_active:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Unknown or inactive zone.")
        open_request = self.db.scalars(
            select(AffiliationRequest).where(
                AffiliationRequest.user_id == user.id, AffiliationRequest.status == "pendiente"
            )
        ).first()
        if open_request is not None:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "You already have an affiliation request under review."
            )
        request = AffiliationRequest(
            user_id=user.id,
            kind=payload.kind,
            business_name=payload.business_name.strip(),
            category_type=(payload.category_type or "").strip() or None,
            zone_slug=zone.slug,
            phone=payload.phone.strip(),
            description=payload.description.strip(),
            vehicle=(payload.vehicle or "").strip() or None,
        )
        self.db.add(request)
        try:
            self.db.commit()  # the partial unique index also stops a concurrent double submit
        except IntegrityError:
            self.db.rollback()
            raise HTTPException(
                status.HTTP_409_CONFLICT, "You already have an affiliation request under review."
            ) from None
        self.db.refresh(request)
        record_audit_event(
            self.db, user.full_name, f"Solicitó afiliación como {payload.kind}", "afiliacion"
        )
        return _to_read(request, user)

    def list_mine(self, current: CurrentUser) -> list[AffiliationRead]:
        user = self.db.get(User, current.user_id)
        rows = self.db.scalars(
            select(AffiliationRequest)
            .where(AffiliationRequest.user_id == current.user_id)
            .order_by(AffiliationRequest.id.desc())
        ).all()
        return [_to_read(r, user) for r in rows]

    # ---- admin -----------------------------------------------------------------------

    def list_all(self, request_status: str | None = None) -> list[AffiliationRead]:
        stmt = select(AffiliationRequest, User).join(User, User.id == AffiliationRequest.user_id)
        if request_status:
            stmt = stmt.where(AffiliationRequest.status == request_status)
        rows = self.db.execute(stmt.order_by(AffiliationRequest.id.desc())).all()
        return [_to_read(r, u) for r, u in rows]

    def _lock_pending(self, request_id: int) -> tuple[AffiliationRequest, User]:
        request = self.db.scalars(
            select(AffiliationRequest).where(AffiliationRequest.id == request_id).with_for_update()
        ).first()
        if request is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Affiliation request not found.")
        if request.status != "pendiente":
            raise HTTPException(status.HTTP_409_CONFLICT, "This request was already resolved.")
        user = self.db.get(User, request.user_id)
        return request, user

    def approve(self, admin: CurrentUser, request_id: int) -> AffiliationRead:
        request, user = self._lock_pending(request_id)
        if user.role != UserRole.CUSTOMER.value:
            raise HTTPException(
                status.HTTP_409_CONFLICT, "The applicant is no longer a customer account."
            )
        for _ in range(MAX_CODE_ATTEMPTS):
            try:
                entity_code = self._create_entity(request, user)
                break
            except IntegrityError:  # another approval took the same code: recompute and retry
                self.db.rollback()
                request, user = self._lock_pending(request_id)
        else:
            raise CodeGenerationError("could not allocate an affiliation code")
        user.role = (
            UserRole.MERCHANT.value if request.kind == "merchant" else UserRole.COURIER.value
        )
        request.status = "aprobada"
        request.entity_code = entity_code
        request.resolved_at = datetime.now(timezone.utc)
        request.resolved_by = admin.user_id
        self.db.commit()
        record_audit_event(
            self.db, "Admin", f"Aprobó afiliación de {user.full_name} ({entity_code})", "afiliacion"
        )
        return _to_read(request, user)

    def _create_entity(self, request: AffiliationRequest, user: User) -> str:
        if request.kind == "merchant":
            code = next_code(self.db, Merchant.code, "c", 1)
            self.db.add(
                Merchant(
                    code=code,
                    name=request.business_name,
                    category_type=request.category_type or "General",
                    zone_slug=request.zone_slug,
                    affiliation_status="activo",
                    is_open=False,  # the owner opens the shop once the catalog is ready
                    description=request.description,
                    owner_user_id=user.id,
                )
            )
        else:
            code = next_code(self.db, Courier.code, "r", 1)
            self.db.add(
                Courier(
                    code=code,
                    name=request.business_name,
                    phone=request.phone,
                    zone_slug=request.zone_slug,
                    affiliation_status="activo",
                    user_id=user.id,
                )
            )
        self.db.flush()
        return code

    def reject(self, admin: CurrentUser, request_id: int, reason: str) -> AffiliationRead:
        request, user = self._lock_pending(request_id)
        request.status = "rechazada"
        request.admin_note = reason.strip()
        request.resolved_at = datetime.now(timezone.utc)
        request.resolved_by = admin.user_id
        self.db.commit()
        record_audit_event(
            self.db, "Admin", f"Rechazó afiliación de {user.full_name}", "afiliacion"
        )
        return _to_read(request, user)
