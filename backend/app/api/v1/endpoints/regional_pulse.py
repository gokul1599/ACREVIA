"""
ACREVIA - Regional Pulse & Intelligence Endpoints (ACREVIA Regional Pulse).
Pillar F: Privacy-preserving regional signal aggregation, evidence verification, and outbreak claim suppression.
"""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from backend.app.database.session import get_db
from backend.app.models.user import User
from backend.app.schemas.regional_pulse import (
    RegionalSignalCreate,
    RegionalSignalResponse,
    RegionalSignalRecoverRequest,
    RegionalSignalReviewRequest,
    OfficialAdvisoryCreate,
    OfficialAdvisoryPublicResponse,
    OfficialAdvisoryAdminResponse,
    OfficialAdvisoryWithdrawRequest,
)
from backend.app.security.dependencies import get_current_user, require_roles
from backend.app.security.permissions import SystemRole
from backend.app.services.regional_pulse_service import RegionalPulseService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/regional-pulse", tags=["ACREVIA Regional Pulse"])


@router.post("/signals", response_model=RegionalSignalResponse, status_code=status.HTTP_201_CREATED)
def aggregate_signal(
    data: RegionalSignalCreate,
    current_user: User = Depends(
        require_roles(
            SystemRole.ADMIN.value,
            SystemRole.AGRICULTURAL_EXPERT.value,
            SystemRole.RESEARCHER.value,
        )
    ),
    db: Session = Depends(get_db),
):
    user_roles = [r.id for r in current_user.roles]
    evidences = getattr(data, "evidences", None)
    signal = RegionalPulseService.aggregate_regional_signal(
        db,
        data=data,
        evidences=evidences,
        actor_roles=user_roles,
        actor_id=current_user.id,
        auto_commit=False,
    )
    is_privileged = any(r in ("ADMIN", "AGRICULTURAL_EXPERT", "RESEARCHER") for r in user_roles)
    sig_data = RegionalSignalResponse.model_validate(signal)
    if not is_privileged:
        sig_data.evidences = []

    try:
        db.commit()
        db.refresh(signal)
    except Exception as exc:
        db.rollback()
        logger.error("Failed to commit regional signal in aggregate_signal: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database transaction failure during regional signal aggregation",
        )
    return sig_data


@router.get("/signals", response_model=List[RegionalSignalResponse], status_code=status.HTTP_200_OK)
def list_signals(
    district: Optional[str] = Query(None),
    crop_id: Optional[str] = Query(None),
    confidence_tier: Optional[str] = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    signals = RegionalPulseService.query_signals(
        db, district=district, crop_id=crop_id, confidence_tier=confidence_tier, limit=limit, offset=offset
    )
    user_roles = [r.id for r in current_user.roles]
    is_privileged = any(r in ("ADMIN", "AGRICULTURAL_EXPERT", "RESEARCHER") for r in user_roles)

    results = []
    for sig in signals:
        # Pre-read dynamic provenance revalidation: closes the stale-publication window
        is_valid = RegionalPulseService.revalidate_signal_provenance(db, sig.id)
        if not is_valid and not is_privileged:
            continue
        if sig.validation_status == "SUPPRESSED_INSUFFICIENT_PROVENANCE" and not is_privileged:
            continue

        sig_data = RegionalSignalResponse.model_validate(sig)
        if not is_privileged:
            sig_data.evidences = []
        results.append(sig_data)

    # Transaction owner commits staged dynamic provenance updates
    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.error("Failed to commit dynamic provenance revalidation in list_signals: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database transaction failure during regional pulse revalidation",
        )

    return results


@router.get("/signals/{signal_id}", response_model=RegionalSignalResponse, status_code=status.HTTP_200_OK)
def get_signal(
    signal_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    sig = RegionalPulseService.get_signal(db, signal_id=signal_id)
    if not sig:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Regional signal not found",
        )

    # Pre-read dynamic provenance revalidation: closes the stale-publication window
    is_valid = RegionalPulseService.revalidate_signal_provenance(db, sig.id)
    # Transaction owner commits staged dynamic provenance update
    try:
        db.commit()
    except Exception as exc:
        db.rollback()
        logger.error("Failed to commit dynamic provenance revalidation in get_signal: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database transaction failure during regional pulse revalidation",
        )

    user_roles = [r.id for r in current_user.roles]
    is_privileged = any(r in ("ADMIN", "AGRICULTURAL_EXPERT", "RESEARCHER") for r in user_roles)

    if (not is_valid or sig.validation_status == "SUPPRESSED_INSUFFICIENT_PROVENANCE") and not is_privileged:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Regional signal not found or suppressed due to insufficient provenance",
        )

    sig_data = RegionalSignalResponse.model_validate(sig)
    if not is_privileged:
        sig_data.evidences = []
    return sig_data


@router.post("/signals/{signal_id}/recover", response_model=RegionalSignalResponse, status_code=status.HTTP_200_OK)
def recover_signal(
    signal_id: str,
    payload: Optional[RegionalSignalRecoverRequest] = None,
    current_user: User = Depends(require_roles(SystemRole.ADMIN.value, SystemRole.AGRICULTURAL_EXPERT.value)),
    db: Session = Depends(get_db),
):
    """
    Restores a previously suppressed regional signal post independent evidence validation.
    Restricted strictly to server-authenticated 'ADMIN' and 'AGRICULTURAL_EXPERT' roles.
    """
    user_roles = [r.id for r in current_user.roles]
    reason = payload.reason if payload else None

    recovered = RegionalPulseService.recover_suppressed_signal(
        db,
        signal_id=signal_id,
        actor_roles=user_roles,
        actor_id=current_user.id,
        reason=reason,
    )

    try:
        db.commit()
        db.refresh(recovered)
    except Exception as exc:
        db.rollback()
        logger.error("Failed to commit regional signal recovery in recover_signal: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database transaction failure during regional signal recovery",
        )

    return RegionalSignalResponse.model_validate(recovered)


@router.post("/signals/{signal_id}/review", response_model=RegionalSignalResponse, status_code=status.HTTP_200_OK)
def review_signal(
    signal_id: str,
    payload: RegionalSignalReviewRequest,
    current_user: User = Depends(require_roles(SystemRole.ADMIN.value, SystemRole.AGRICULTURAL_EXPERT.value)),
    db: Session = Depends(get_db),
):
    """D-03 Option C (EXP-AUTH-01): Independent agronomic peer review endpoint."""
    user_roles = [r.id for r in current_user.roles]
    reviewed = RegionalPulseService.review_signal(
        db,
        signal_id=signal_id,
        reviewer_id=current_user.id,
        actor_roles=user_roles,
        decision=payload.decision,
        review_notes=payload.review_notes,
    )
    try:
        db.commit()
        db.refresh(reviewed)
    except Exception as exc:
        db.rollback()
        logger.error("Failed to commit regional signal review: %s", exc)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Database transaction failure during regional signal review",
        )
    return RegionalSignalResponse.model_validate(reviewed)


@router.post("/advisories", response_model=OfficialAdvisoryAdminResponse, status_code=status.HTTP_201_CREATED)
def publish_advisory(
    data: OfficialAdvisoryCreate,
    current_user: User = Depends(require_roles(SystemRole.ADMIN.value)),
    db: Session = Depends(get_db),
):
    """D-01 Option B: Publish zero-telemetry advisory into official_advisories."""
    user_roles = [r.id for r in current_user.roles]
    advisory = RegionalPulseService.publish_official_advisory(
        db, data=data, actor_roles=user_roles, actor_id=current_user.id
    )
    try:
        db.commit()
        db.refresh(advisory)
    except Exception as exc:
        db.rollback()
        logger.error("Failed to commit official advisory: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Database transaction failure")
    return OfficialAdvisoryAdminResponse.model_validate(advisory)


@router.get("/advisories", response_model=List[OfficialAdvisoryPublicResponse], status_code=status.HTTP_200_OK)
def list_advisories(
    district: Optional[str] = Query(None),
    crop_id: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """D-01 Option B: Public/farmer read endpoint returning stripped OfficialAdvisoryPublicResponse."""
    advisories = RegionalPulseService.list_public_official_advisories(db, district=district, crop_id=crop_id)
    return [OfficialAdvisoryPublicResponse.model_validate(a) for a in advisories]


@router.post("/advisories/{advisory_id}/withdraw", response_model=OfficialAdvisoryAdminResponse, status_code=status.HTTP_200_OK)
def withdraw_advisory(
    advisory_id: str,
    payload: OfficialAdvisoryWithdrawRequest,
    current_user: User = Depends(require_roles(SystemRole.ADMIN.value)),
    db: Session = Depends(get_db),
):
    user_roles = [r.id for r in current_user.roles]
    advisory = RegionalPulseService.withdraw_official_advisory(
        db, advisory_id=advisory_id, reason=payload.reason, actor_roles=user_roles, actor_id=current_user.id
    )
    try:
        db.commit()
        db.refresh(advisory)
    except Exception as exc:
        db.rollback()
        logger.error("Failed to commit advisory withdrawal: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Database transaction failure")
    return OfficialAdvisoryAdminResponse.model_validate(advisory)


@router.post("/advisories/{advisory_id}/supersede", response_model=OfficialAdvisoryAdminResponse, status_code=status.HTTP_201_CREATED)
def supersede_advisory(
    advisory_id: str,
    data: OfficialAdvisoryCreate,
    current_user: User = Depends(require_roles(SystemRole.ADMIN.value)),
    db: Session = Depends(get_db),
):
    user_roles = [r.id for r in current_user.roles]
    new_advisory = RegionalPulseService.supersede_official_advisory(
        db, advisory_id=advisory_id, new_data=data, actor_roles=user_roles, actor_id=current_user.id
    )
    try:
        db.commit()
        db.refresh(new_advisory)
    except Exception as exc:
        db.rollback()
        logger.error("Failed to commit advisory supersession: %s", exc)
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Database transaction failure")
    return OfficialAdvisoryAdminResponse.model_validate(new_advisory)
