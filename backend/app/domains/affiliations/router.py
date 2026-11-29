from typing import Literal

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.rate_limit import limit_by_user
from app.core.rbac import CurrentUser, UserRole, get_current_user, require_roles
from app.domains.affiliations.schemas import AffiliationCreate, AffiliationRead, AffiliationReject
from app.domains.affiliations.service import AffiliationService

router = APIRouter(prefix="/affiliations", tags=["affiliations"])


@router.post(
    "/",
    response_model=AffiliationRead,
    status_code=201,
    dependencies=[Depends(limit_by_user("affiliation", 5, 3600))],
)
def request_affiliation(
    payload: AffiliationCreate,
    current_user: CurrentUser = Depends(require_roles(UserRole.CUSTOMER)),
    db: Session = Depends(get_db),
) -> AffiliationRead:
    return AffiliationService(db).create(current_user, payload)


@router.get("/me", response_model=list[AffiliationRead])
def my_requests(
    current_user: CurrentUser = Depends(get_current_user), db: Session = Depends(get_db)
) -> list[AffiliationRead]:
    return AffiliationService(db).list_mine(current_user)


@router.get("/", response_model=list[AffiliationRead])
def list_requests(
    request_status: Literal["pendiente", "aprobada", "rechazada"] | None = Query(
        default=None, alias="status"
    ),
    _: CurrentUser = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> list[AffiliationRead]:
    return AffiliationService(db).list_all(request_status)


@router.post("/{request_id}/approve", response_model=AffiliationRead)
def approve_request(
    request_id: int,
    admin: CurrentUser = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> AffiliationRead:
    return AffiliationService(db).approve(admin, request_id)


@router.post("/{request_id}/reject", response_model=AffiliationRead)
def reject_request(
    request_id: int,
    payload: AffiliationReject,
    admin: CurrentUser = Depends(require_roles(UserRole.ADMIN)),
    db: Session = Depends(get_db),
) -> AffiliationRead:
    return AffiliationService(db).reject(admin, request_id, payload.reason)
