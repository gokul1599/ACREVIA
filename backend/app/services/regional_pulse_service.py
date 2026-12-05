"""
ACREVIA - Regional Pulse & Intelligence Domain Service (ACREVIA Regional Pulse).
Pillar F: Privacy-preserving regional signal aggregation, minimum farm threshold (N >= 3),
and sensational outbreak claim suppression.
"""

from datetime import datetime, timezone
import logging
import re
import uuid
from typing import Any, Dict, List, Optional
from fastapi import HTTPException, status
from sqlalchemy import select, or_
from sqlalchemy.orm import Session, selectinload

from backend.app.models.regional_pulse import (
    RegionalSignal,
    RegionalSignalEvidence,
    OfficialAdvisory,
    ProvenanceOutboxEvent,
)
from backend.app.schemas.regional_pulse import RegionalSignalCreate, OfficialAdvisoryCreate

logger = logging.getLogger(__name__)

MINIMUM_DISTINCT_FARMS_THRESHOLD = 3

PANIC_KEYWORDS = [
    r"\boutbreak\b",
    r"\bepidemic\b",
    r"\bdevastation\b",
    r"\btotal\s+crop\s+loss\b",
    r"\bdisaster\b",
    r"\bcatastrophe\b",
    r"\bcrisis\b",
    r"\bpest\s+plague\b",
]


class RegionalPulseService:

    @staticmethod
    def sanitize_outbreak_language(text: str) -> tuple[str, bool]:
        suppressed = False
        sanitized = text
        for pattern in PANIC_KEYWORDS:
            if re.search(pattern, sanitized, flags=re.IGNORECASE):
                suppressed = True
                sanitized = re.sub(
                    pattern,
                    "elevated observation surge",
                    sanitized,
                    flags=re.IGNORECASE,
                )
        return sanitized, suppressed

    @staticmethod
    def aggregate_regional_signal(
        db: Session,
        data: RegionalSignalCreate,
        evidences: Optional[List[Dict[str, Any]]] = None,
        actor_roles: Optional[List[str]] = None,
        actor_id: Optional[str] = None,
        auto_commit: bool = False,
    ) -> RegionalSignal:
        from backend.app.models.farm import Farm
        from backend.app.models.observation import Observation
        from backend.app.models.risk_alert import RiskAlert
        from backend.app.services.audit_service import AuditService

        # Authority Guardrail 0: Verify role-to-claim authorization matrix
        # Fail-closed: missing actor_roles context defaults to empty roles
        effective_roles = actor_roles if actor_roles is not None else []
        if data.confidence_tier == "OFFICIAL_ADVISORY" and "ADMIN" not in effective_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Official state advisories can only be published by administrative authorities with verified source provenance.",
            )

        # Check if evidences are provided either explicitly or via data model
        effective_evidences = evidences or getattr(data, "evidences", None)

        # Privacy & Reliability Guardrail 1: Enforce verified minimum distinct farms
        verified_distinct_farms = 0
        valid_evidences_to_persist: List[Dict[str, Any]] = []
        if effective_evidences:
            verified_farm_ids = set()
            seen_evidence_keys = set()
            for ev in effective_evidences:
                if isinstance(ev, dict):
                    ref_id = ev.get("evidence_reference_id")
                    ev_type = ev.get("evidence_type", "OBSERVATION_REF")
                    notes = ev.get("evidence_notes")
                else:
                    ref_id = getattr(ev, "evidence_reference_id", None)
                    ev_type = getattr(ev, "evidence_type", "OBSERVATION_REF")
                    notes = getattr(ev, "evidence_notes", None)

                if not ref_id:
                    continue

                ev_key = (ev_type, ref_id)

                if ev_type in ("OBSERVATION_REF", "OBSERVATION"):
                    obs = db.get(Observation, ref_id)
                    if not obs or not obs.farm_id:
                        continue
                    farm = db.get(Farm, obs.farm_id)
                    if not farm or farm.is_archived:
                        continue
                    # Cross-region boundary check: farm district must match signal district
                    if farm.district.strip().lower() != data.district.strip().lower():
                        logger.warning(f"Excluding evidence {ref_id}: farm district '{farm.district}' mismatches signal district '{data.district}'")
                        continue
                    # Time window check: observation date must fall within signal window
                    obs_date = obs.created_at.date() if hasattr(obs, "created_at") and obs.created_at else None
                    if obs_date and (obs_date < data.observed_start_date or obs_date > data.observed_end_date):
                        logger.warning(f"Excluding evidence {ref_id}: observation date {obs_date} outside window [{data.observed_start_date}, {data.observed_end_date}]")
                        continue
                    verified_farm_ids.add(farm.id)
                    if ev_key not in seen_evidence_keys:
                        seen_evidence_keys.add(ev_key)
                        valid_evidences_to_persist.append({
                            "evidence_type": "OBSERVATION_REF",
                            "evidence_reference_id": ref_id,
                            "evidence_notes": notes,
                        })

                elif ev_type in ("RISKCAST_ALERT", "RISK_ALERT"):
                    alert = db.get(RiskAlert, ref_id)
                    if not alert or not alert.farm_id:
                        continue
                    farm = db.get(Farm, alert.farm_id)
                    if not farm or farm.is_archived:
                        continue
                    if farm.district.strip().lower() != data.district.strip().lower():
                        logger.warning(f"Excluding alert evidence {ref_id}: farm district '{farm.district}' mismatches signal district '{data.district}'")
                        continue
                    alert_date = alert.created_at.date() if hasattr(alert, "created_at") and alert.created_at else None
                    if alert_date and (alert_date < data.observed_start_date or alert_date > data.observed_end_date):
                        logger.warning(f"Excluding alert evidence {ref_id}: alert date {alert_date} outside window [{data.observed_start_date}, {data.observed_end_date}]")
                        continue
                    verified_farm_ids.add(farm.id)
                    if ev_key not in seen_evidence_keys:
                        seen_evidence_keys.add(ev_key)
                        valid_evidences_to_persist.append({
                            "evidence_type": "RISK_ALERT",
                            "evidence_reference_id": ref_id,
                            "evidence_notes": notes,
                        })
                else:
                    logger.warning(f"Excluding evidence {ref_id}: unsupported evidence type '{ev_type}'")
                    continue

            verified_distinct_farms = len(verified_farm_ids)
            if verified_distinct_farms < MINIMUM_DISTINCT_FARMS_THRESHOLD:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Regional signal aggregation requires verified evidence from at least "
                        f"{MINIMUM_DISTINCT_FARMS_THRESHOLD} distinct farms matching district '{data.district}' "
                        f"and observation window [{data.observed_start_date} to {data.observed_end_date}] "
                        f"(found {verified_distinct_farms}) to preserve farm anonymity."
                    ),
                )
        else:
            # Unlinked requests: client assertions of distinct_farms_count without evidence are strictly rejected
            if data.confidence_tier != "OFFICIAL_ADVISORY":
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=(
                        f"Regional signal aggregation requires verified evidence records linking at least "
                        f"{MINIMUM_DISTINCT_FARMS_THRESHOLD} distinct farms. Client-supplied assertions without evidence are rejected."
                    ),
                )
            # Official state advisories without plot telemetry have count 0
            verified_distinct_farms = 0

        final_distinct_count = verified_distinct_farms

        # Count Derivation Guardrail: source observation count is server-derived from unique verified evidence records
        if valid_evidences_to_persist:
            final_source_obs_count = len(valid_evidences_to_persist)
        else:
            final_source_obs_count = 0

        # Anti-Panic Guardrail 2: Detect and suppress unverified sensational outbreak claims
        title_clean, suppressed_title = RegionalPulseService.sanitize_outbreak_language(data.signal_title)
        summary_clean, suppressed_summary = RegionalPulseService.sanitize_outbreak_language(data.signal_summary)
        action_clean, suppressed_action = RegionalPulseService.sanitize_outbreak_language(data.recommended_action)
        outbreak_suppressed = suppressed_title or suppressed_summary or suppressed_action

        # Server-enforced validation status lifecycle
        if data.confidence_tier == "OFFICIAL_ADVISORY":
            validation_status = "OFFICIAL_ALERT"
        elif data.confidence_tier == "EXPERT_REVIEWED":
            # Only AGRICULTURAL_EXPERT or ADMIN can confirm an expert review; researcher drafts and unattributed callers remain UNVALIDATED_OBSERVATION
            if not any(r in ("AGRICULTURAL_EXPERT", "ADMIN") for r in effective_roles):
                validation_status = "UNVALIDATED_OBSERVATION"
            else:
                validation_status = "EXPERT_CONFIRMED"
        else:
            validation_status = "UNVALIDATED_OBSERVATION"

        signal = RegionalSignal(
            district=data.district.strip(),
            state=data.state,
            crop_id=data.crop_id.lower(),
            signal_category=data.signal_category,
            signal_title=title_clean.strip(),
            signal_summary=summary_clean.strip(),
            confidence_tier=data.confidence_tier,
            source_observation_count=final_source_obs_count,
            distinct_farms_count=final_distinct_count,
            is_outbreak_claim_suppressed=outbreak_suppressed,
            validation_status=validation_status,
            recommended_action=action_clean.strip(),
            observed_start_date=data.observed_start_date,
            observed_end_date=data.observed_end_date,
            created_by_user_id=actor_id,
        )
        db.add(signal)
        db.flush()

        if valid_evidences_to_persist:
            for ev in valid_evidences_to_persist:
                evidence_item = RegionalSignalEvidence(
                    signal_id=signal.id,
                    evidence_type=ev["evidence_type"],
                    evidence_reference_id=ev["evidence_reference_id"],
                    evidence_notes=ev.get("evidence_notes"),
                )
                db.add(evidence_item)

        # Stage append-only AuditLog record atomically in caller's session
        if actor_id:
            AuditService.stage_activity(
                db=db,
                action="CREATE_REGIONAL_SIGNAL",
                resource_type="REGIONAL_SIGNAL",
                resource_id=signal.id,
                user_id=actor_id,
                metadata={
                    "signal_id": signal.id,
                    "district": signal.district,
                    "crop_id": signal.crop_id,
                    "confidence_tier": signal.confidence_tier,
                    "validation_status": signal.validation_status,
                    "distinct_farms_count": signal.distinct_farms_count,
                    "source_observation_count": signal.source_observation_count,
                    "is_outbreak_claim_suppressed": signal.is_outbreak_claim_suppressed,
                },
            )

        if auto_commit:
            db.commit()
            db.refresh(signal)

        logger.info(
            "Aggregated regional signal %s for %s in %s (distinct_farms=%d, suppressed=%s)",
            signal.id,
            signal.crop_id,
            signal.district,
            signal.distinct_farms_count,
            signal.is_outbreak_claim_suppressed,
        )
        return signal

    @staticmethod
    def get_signal(db: Session, signal_id: str) -> Optional[RegionalSignal]:
        stmt = (
            select(RegionalSignal)
            .options(selectinload(RegionalSignal.evidences))
            .where(RegionalSignal.id == signal_id)
        )
        return db.scalars(stmt).first()

    @staticmethod
    def query_signals(
        db: Session,
        district: Optional[str] = None,
        crop_id: Optional[str] = None,
        confidence_tier: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> List[RegionalSignal]:
        stmt = (
            select(RegionalSignal)
            .options(selectinload(RegionalSignal.evidences))
            .order_by(RegionalSignal.observed_end_date.desc())
        )
        if district:
            stmt = stmt.where(RegionalSignal.district == district)
        if crop_id:
            stmt = stmt.where(RegionalSignal.crop_id == crop_id.lower())
        if confidence_tier:
            stmt = stmt.where(RegionalSignal.confidence_tier == confidence_tier)

        return list(db.scalars(stmt.offset(offset).limit(limit)).all())

    @staticmethod
    def revalidate_signal_provenance(db: Session, signal_id: str) -> bool:
        """
        Revalidates distinct farm count from linked evidence records post-publication.
        Closes the stale-publication window dynamically.
        
        FAIL-CLOSED INVARIANTS:
        1. Measured Insufficiency vs. Inability to Verify:
           - If verification completes and distinct farms < MINIMUM_DISTINCT_FARMS_THRESHOLD (3),
             the signal is staged for update to 'SUPPRESSED_INSUFFICIENT_PROVENANCE' with the
             actual measured count, and public visibility is suppressed (returns False).
           - If a database exception or query failure occurs, provenance is UNVERIFIABLE.
             The current request fails closed immediately (returns False), but the database
             is NOT falsely updated to record distinct_farms_count = 0 or 'insufficient provenance',
             preserving data integrity.
        2. Transaction Isolation & Rollback Scope:
           - Uses a nested transaction (SAVEPOINT via db.begin_nested()) to isolate revalidation.
           - If an exception occurs, only the nested savepoint is rolled back, preventing
             PostgreSQL 25P02 aborted-transaction state while avoiding unintended rollbacks of
             unrelated work in the caller's session.
        3. Strict Transaction Ownership Contract:
           - This helper executes inside the caller's session and savepoint; it NEVER calls
             `db.commit()` or `db.rollback()`.
           - Outer transaction ownership remains exclusively with the caller.
           - Returning False guarantees response-level suppression at the HTTP gateway.
           - Persistent database suppression occurs when the caller commits their transaction.
        """
        from backend.app.models.farm import Farm
        from backend.app.models.observation import Observation
        from backend.app.models.risk_alert import RiskAlert

        try:
            # Execute within a savepoint so any query failure does not taint the caller's transaction
            with db.begin_nested():
                signal = RegionalPulseService.get_signal(db, signal_id)
                if not signal:
                    return False

                if signal.confidence_tier == "OFFICIAL_ADVISORY":
                    return True

                if not signal.evidences:
                    signal.distinct_farms_count = 0
                    signal.validation_status = "SUPPRESSED_INSUFFICIENT_PROVENANCE"
                    return False

                verified_farms = set()
                for ev in signal.evidences:
                    if ev.evidence_type in ("OBSERVATION_REF", "OBSERVATION"):
                        obs = db.get(Observation, ev.evidence_reference_id)
                        if not obs or not obs.farm_id:
                            continue
                        farm = db.get(Farm, obs.farm_id)
                        if not farm or farm.is_archived:
                            continue
                        # Cross-region boundary check: farm district must match signal district
                        if farm.district.strip().lower() != signal.district.strip().lower():
                            continue
                        # Time window check: observation date must fall within signal window
                        obs_date = obs.created_at.date() if hasattr(obs, "created_at") and obs.created_at else None
                        if obs_date and (obs_date < signal.observed_start_date or obs_date > signal.observed_end_date):
                            continue
                        verified_farms.add(farm.id)

                    elif ev.evidence_type in ("RISKCAST_ALERT", "RISK_ALERT"):
                        alert = db.get(RiskAlert, ev.evidence_reference_id)
                        if not alert or not alert.farm_id:
                            continue
                        farm = db.get(Farm, alert.farm_id)
                        if not farm or farm.is_archived:
                            continue
                        if farm.district.strip().lower() != signal.district.strip().lower():
                            continue
                        alert_date = alert.created_at.date() if hasattr(alert, "created_at") and alert.created_at else None
                        if alert_date and (alert_date < signal.observed_start_date or alert_date > signal.observed_end_date):
                            continue
                        verified_farms.add(farm.id)

                current_count = len(verified_farms)
                signal.distinct_farms_count = current_count

                if current_count < MINIMUM_DISTINCT_FARMS_THRESHOLD:
                    signal.validation_status = "SUPPRESSED_INSUFFICIENT_PROVENANCE"
                    logger.warning(
                        f"Signal {signal_id} suppressed: verified distinct farms dropped to {current_count} (< {MINIMUM_DISTINCT_FARMS_THRESHOLD})"
                    )
                    return False

                return True

        except Exception as exc:
            # Provenance cannot be verified due to infrastructure / database error.
            # Response fails closed immediately (return False).
            # Do NOT write distinct_farms_count = 0 or claim "insufficient provenance" when count was unmeasurable.
            logger.error("Signal provenance revalidation failed (unverifiable) for signal %s: %s", signal_id, exc)
            return False

    @staticmethod
    def recover_suppressed_signal(
        db: Session,
        signal_id: str,
        actor_roles: list,
        actor_id: Optional[str] = None,
        reason: Optional[str] = None,
        client_ip: Optional[str] = None,
    ) -> RegionalSignal:
        """
        Explicit administrative / expert recovery workflow (Policy B).
        Restores a previously suppressed signal if and only if:
        1. The actor possesses privileged authority ('ADMIN' or 'AGRICULTURAL_EXPERT').
        2. Fresh evidence revalidation proves verified distinct farms >= 3.
        3. Enforces semantic distinction:
           - AGRICULTURAL_EXPERT -> 'EXPERT_CONFIRMED'
           - ADMIN (non-expert)   -> 'ADMIN_CONFIRMED'
        4. Replay protection: raises HTTP 409 Conflict if already recovered.
        5. Atomically stages an append-only AuditLog record in the caller's session.
        6. Strictly preserves outer transaction ownership: helper NEVER commits or rolls back.
        """
        from fastapi import HTTPException, status
        from backend.app.models.farm import Farm
        from backend.app.models.observation import Observation
        from backend.app.models.risk_alert import RiskAlert
        from backend.app.services.audit_service import AuditService

        is_privileged = any(r in ("ADMIN", "AGRICULTURAL_EXPERT") for r in actor_roles)
        if not is_privileged:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only ADMIN or AGRICULTURAL_EXPERT roles may recover a suppressed signal",
            )

        # Acquire row-level lock on signal to serialize concurrent recovery operations
        # populate_existing=True ensures identity map is refreshed with latest database state
        stmt = (
            select(RegionalSignal)
            .options(selectinload(RegionalSignal.evidences))
            .where(RegionalSignal.id == signal_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        signal = db.scalars(stmt).first()
        if not signal:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Regional signal not found")

        # Replay / State Conflict Verification
        if signal.validation_status in ("EXPERT_CONFIRMED", "ADMIN_CONFIRMED"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Signal is already recovered (current status: {signal.validation_status})",
            )

        if signal.validation_status != "SUPPRESSED_INSUFFICIENT_PROVENANCE":
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Signal is not suppressed (current status: {signal.validation_status})",
            )

        verified_farms = set()

        # Deterministic relationship & evidence locking protocol:
        # Level 1: RegionalSignal (locked FOR UPDATE above)
        # Level 2: RegionalSignalEvidence association records locked FOR SHARE in ascending order
        evidence_stmt = (
            select(RegionalSignalEvidence)
            .where(RegionalSignalEvidence.signal_id == signal_id)
            .order_by(RegionalSignalEvidence.id.asc())
            .with_for_update(read=True)
            .execution_options(populate_existing=True)
        )
        evidences = list(db.scalars(evidence_stmt).all())

        if evidences:
            # Level 3: Observation rows locked FOR SHARE in ascending order
            # Level 4: RiskAlert rows locked FOR SHARE in ascending order
            obs_ids = sorted({ev.evidence_reference_id for ev in evidences if ev.evidence_type in ("OBSERVATION_REF", "OBSERVATION")})
            alert_ids = sorted({ev.evidence_reference_id for ev in evidences if ev.evidence_type in ("RISKCAST_ALERT", "RISK_ALERT")})

            observations = {}
            if obs_ids:
                obs_stmt = (
                    select(Observation)
                    .where(Observation.id.in_(obs_ids))
                    .order_by(Observation.id.asc())
                    .with_for_update(read=True)
                    .execution_options(populate_existing=True)
                )
                observations = {o.id: o for o in db.scalars(obs_stmt).all()}

            alerts = {}
            if alert_ids:
                alert_stmt = (
                    select(RiskAlert)
                    .where(RiskAlert.id.in_(alert_ids))
                    .order_by(RiskAlert.id.asc())
                    .with_for_update(read=True)
                    .execution_options(populate_existing=True)
                )
                alerts = {a.id: a for a in db.scalars(alert_stmt).all()}

            # Level 5: Farm rows locked FOR SHARE in ascending order
            farm_ids = sorted({
                obs.farm_id for obs in observations.values() if obs and obs.farm_id
            } | {
                alert.farm_id for alert in alerts.values() if alert and alert.farm_id
            })

            farms = {}
            if farm_ids:
                farm_stmt = (
                    select(Farm)
                    .where(Farm.id.in_(farm_ids))
                    .order_by(Farm.id.asc())
                    .with_for_update(read=True)
                    .execution_options(populate_existing=True)
                )
                farms = {f.id: f for f in db.scalars(farm_stmt).all()}

            # Post-lock recalculated provenance using freshly locked, populated records
            for ev in evidences:
                if ev.evidence_type in ("OBSERVATION_REF", "OBSERVATION"):
                    obs = observations.get(ev.evidence_reference_id)
                    if not obs or not obs.farm_id:
                        continue
                    farm = farms.get(obs.farm_id)
                    if not farm or farm.is_archived:
                        continue
                    if farm.district.strip().lower() != signal.district.strip().lower():
                        continue
                    obs_date = obs.created_at.date() if hasattr(obs, "created_at") and obs.created_at else None
                    if obs_date and (obs_date < signal.observed_start_date or obs_date > signal.observed_end_date):
                        continue
                    verified_farms.add(farm.id)

                elif ev.evidence_type in ("RISKCAST_ALERT", "RISK_ALERT"):
                    alert = alerts.get(ev.evidence_reference_id)
                    if not alert or not alert.farm_id:
                        continue
                    farm = farms.get(alert.farm_id)
                    if not farm or farm.is_archived:
                        continue
                    if farm.district.strip().lower() != signal.district.strip().lower():
                        continue
                    alert_date = alert.created_at.date() if hasattr(alert, "created_at") and alert.created_at else None
                    if alert_date and (alert_date < signal.observed_start_date or alert_date > signal.observed_end_date):
                        continue
                    verified_farms.add(farm.id)

        current_count = len(verified_farms)
        signal.distinct_farms_count = current_count

        if current_count < MINIMUM_DISTINCT_FARMS_THRESHOLD:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Cannot recover signal: verified distinct farms remains below minimum privacy threshold",
            )

        # Semantic distinction between AGRICULTURAL_EXPERT and ADMIN
        previous_status = signal.validation_status
        if "AGRICULTURAL_EXPERT" in actor_roles:
            effective_role = "AGRICULTURAL_EXPERT"
            new_status = "EXPERT_CONFIRMED"
        else:
            effective_role = "ADMIN"
            new_status = "ADMIN_CONFIRMED"

        signal.validation_status = new_status
        signal.is_outbreak_claim_suppressed = False

        # Stage append-only AuditLog record atomically in current session
        effective_actor_id = actor_id or f"system:{effective_role.lower()}"
        AuditService.stage_activity(
            db=db,
            action="RECOVER_SUPPRESSED_SIGNAL",
            resource_type="REGIONAL_SIGNAL",
            resource_id=signal.id,
            user_id=effective_actor_id,
            ip_address=client_ip,
            metadata={
                "signal_id": signal.id,
                "previous_status": previous_status,
                "new_status": new_status,
                "actor_role": effective_role,
                "actor_id": effective_actor_id,
                "verified_distinct_farms_count": current_count,
                "reason": reason or "Explicit authorized recovery",
                "recovered_at": datetime.now(timezone.utc).isoformat(),
            },
        )

        return signal

    @staticmethod
    def stage_provenance_outbox_event(
        db: Session,
        entity_type: str,
        entity_id: str,
        event_type: str,
        district: Optional[str] = None,
        idempotency_key: Optional[str] = None,
    ) -> ProvenanceOutboxEvent:
        """
        Stages a transactional outbox event in the caller's active DB transaction
        when underlying Farm, Observation, or RiskAlert state changes.
        """
        key = idempotency_key or f"{entity_type}:{entity_id}:{event_type}:{uuid.uuid4()}"
        existing = db.scalars(
            select(ProvenanceOutboxEvent).where(ProvenanceOutboxEvent.idempotency_key == key)
        ).first()
        if existing:
            return existing

        event = ProvenanceOutboxEvent(
            entity_type=entity_type,
            entity_id=entity_id,
            district=district,
            event_type=event_type,
            idempotency_key=key,
            status="PENDING",
        )
        db.add(event)
        return event

    @staticmethod
    def process_provenance_outbox(
        db: Session,
        batch_size: int = 50,
        max_attempts: int = 3,
    ) -> Dict[str, int]:
        """
        OUTBOX-CONSUMER-01: Bounded, idempotent at-least-once outbox processor.
        Claims PENDING ProvenanceOutboxEvent rows, resolves affected RegionalSignal IDs,
        and invokes revalidate_signal_provenance() inside per-event savepoints.
        Preserves outer caller transaction ownership (never calls commit/rollback).
        """
        from backend.app.models.observation import Observation
        from backend.app.models.risk_alert import RiskAlert

        stats = {"claimed": 0, "processed": 0, "retried": 0, "dead_lettered": 0}
        stmt = (
            select(ProvenanceOutboxEvent)
            .where(
                ProvenanceOutboxEvent.status == "PENDING",
                ProvenanceOutboxEvent.attempts < max_attempts,
            )
            .order_by(ProvenanceOutboxEvent.created_at.asc())
            .limit(batch_size)
        )
        bind = db.get_bind()
        if bind is not None and bind.dialect.name == "postgresql":
            stmt = stmt.with_for_update(skip_locked=True)

        events = list(db.scalars(stmt).all())
        stats["claimed"] = len(events)

        for ev in events:
            try:
                with db.begin_nested():
                    signal_ids = set()
                    if ev.entity_type == "OBSERVATION":
                        rows = db.scalars(
                            select(RegionalSignalEvidence.signal_id).where(
                                RegionalSignalEvidence.evidence_type.in_(("OBSERVATION_REF", "OBSERVATION")),
                                RegionalSignalEvidence.evidence_reference_id == ev.entity_id,
                            )
                        ).all()
                        signal_ids.update(rows)
                    elif ev.entity_type == "RISK_ALERT":
                        rows = db.scalars(
                            select(RegionalSignalEvidence.signal_id).where(
                                RegionalSignalEvidence.evidence_type.in_(("RISKCAST_ALERT", "RISK_ALERT")),
                                RegionalSignalEvidence.evidence_reference_id == ev.entity_id,
                            )
                        ).all()
                        signal_ids.update(rows)
                    elif ev.entity_type == "FARM":
                        obs_ids = list(
                            db.scalars(select(Observation.id).where(Observation.farm_id == ev.entity_id)).all()
                        )
                        alert_ids = list(
                            db.scalars(select(RiskAlert.id).where(RiskAlert.farm_id == ev.entity_id)).all()
                        )
                        if obs_ids:
                            signal_ids.update(
                                db.scalars(
                                    select(RegionalSignalEvidence.signal_id).where(
                                        RegionalSignalEvidence.evidence_type.in_(("OBSERVATION_REF", "OBSERVATION")),
                                        RegionalSignalEvidence.evidence_reference_id.in_(obs_ids),
                                    )
                                ).all()
                            )
                        if alert_ids:
                            signal_ids.update(
                                db.scalars(
                                    select(RegionalSignalEvidence.signal_id).where(
                                        RegionalSignalEvidence.evidence_type.in_(("RISKCAST_ALERT", "RISK_ALERT")),
                                        RegionalSignalEvidence.evidence_reference_id.in_(alert_ids),
                                    )
                                ).all()
                            )

                    for sig_id in sorted(signal_ids):
                        RegionalPulseService.revalidate_signal_provenance(db, sig_id)

                    ev.attempts = (ev.attempts or 0) + 1
                    ev.status = "PROCESSED"
                    ev.processed_at = datetime.now(timezone.utc)
                    ev.last_error = None
                    stats["processed"] += 1
            except Exception as exc:
                ev.attempts = (ev.attempts or 0) + 1
                ev.last_error = str(exc)[:500]
                if ev.attempts >= max_attempts:
                    ev.status = "DEAD_LETTER"
                    stats["dead_lettered"] += 1
                else:
                    stats["retried"] += 1

        return stats

    @staticmethod
    def review_signal(
        db: Session,
        signal_id: str,
        reviewer_id: str,
        actor_roles: List[str],
        decision: str,
        review_notes: Optional[str] = None,
    ) -> RegionalSignal:
        """
        D-03 Option C (EXP-AUTH-01): Independent agronomic peer-review workflow.
        Enforces:
        1. Privileged role ('AGRICULTURAL_EXPERT' or 'ADMIN').
        2. Separation of duties: reviewer_id != created_by_user_id for promotions.
        3. Expert standing: ExpertProfile.verification_status == 'APPROVED' and active
           ExpertDistrictAssignment matching signal.district (for AGRICULTURAL_EXPERT).
        4. Row-level FOR UPDATE lock + 409 Conflict on already-reviewed signals.
        """
        from backend.app.models.expert_profile import ExpertProfile, ExpertDistrictAssignment
        from backend.app.services.audit_service import AuditService

        is_expert = "AGRICULTURAL_EXPERT" in actor_roles
        is_admin = "ADMIN" in actor_roles
        if not (is_expert or is_admin):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only verified AGRICULTURAL_EXPERT or ADMIN roles may review regional signals",
            )

        if is_expert and not is_admin:
            profile = db.scalars(
                select(ExpertProfile).where(ExpertProfile.user_id == reviewer_id)
            ).first()
            if not profile or profile.verification_status != "APPROVED":
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Expert profile must be APPROVED before reviewing regional signals",
                )

        stmt = (
            select(RegionalSignal)
            .where(RegionalSignal.id == signal_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        signal = db.scalars(stmt).first()
        if not signal:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Regional signal not found")

        if is_expert and not is_admin:
            assignment = db.scalars(
                select(ExpertDistrictAssignment).where(
                    ExpertDistrictAssignment.user_id == reviewer_id,
                    ExpertDistrictAssignment.district == signal.district,
                    ExpertDistrictAssignment.is_active == True,
                )
            ).first()
            if not assignment:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail=f"Expert is not assigned to district '{signal.district}'",
                )

        if signal.created_by_user_id and signal.created_by_user_id == reviewer_id:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Reviewer cannot self-review or promote their own regional signal",
            )

        if signal.validation_status in ("EXPERT_CONFIRMED", "REJECTED_BY_EXPERT"):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Signal has already been reviewed (status: {signal.validation_status})",
            )

        if signal.validation_status not in ("UNVALIDATED_OBSERVATION", "PENDING_EXPERT_REVIEW"):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Signal status '{signal.validation_status}' is not eligible for expert review",
            )

        previous_status = signal.validation_status
        signal.validation_status = "EXPERT_CONFIRMED" if decision == "APPROVE" else "REJECTED_BY_EXPERT"
        signal.reviewed_by_user_id = reviewer_id
        signal.reviewed_at = datetime.now(timezone.utc)
        signal.review_notes = review_notes
        signal.source_version = (signal.source_version or 1) + 1

        AuditService.stage_activity(
            db=db,
            action="REVIEW_REGIONAL_SIGNAL",
            resource_type="REGIONAL_SIGNAL",
            resource_id=signal.id,
            user_id=reviewer_id,
            metadata={
                "signal_id": signal.id,
                "previous_status": previous_status,
                "new_status": signal.validation_status,
                "decision": decision,
            },
        )
        return signal

    @staticmethod
    def publish_official_advisory(
        db: Session,
        data: OfficialAdvisoryCreate,
        actor_roles: List[str],
        actor_id: str,
    ) -> OfficialAdvisory:
        """D-01 Option B: Publish zero-telemetry advisory in dedicated official_advisories table."""
        from backend.app.services.audit_service import AuditService

        if "ADMIN" not in actor_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Only ADMIN roles may publish official advisories",
            )

        title_clean, _ = RegionalPulseService.sanitize_outbreak_language(data.advisory_title)
        body_clean, _ = RegionalPulseService.sanitize_outbreak_language(data.advisory_body)
        action_clean, _ = RegionalPulseService.sanitize_outbreak_language(data.recommended_action)

        advisory = OfficialAdvisory(
            district=data.district,
            state=data.state,
            crop_id=data.crop_id,
            advisory_title=title_clean.strip(),
            advisory_body=body_clean.strip(),
            recommended_action=action_clean.strip(),
            source_category=data.source_category,
            publication_status="PUBLISHED" if data.publish_immediately else "DRAFT",
            effective_from=data.effective_from,
            expires_at=data.expires_at,
            issuing_agency=data.issuing_agency,
            source_url=data.source_url,
            gazette_id=data.gazette_id,
            verification_doc_hash=data.verification_doc_hash,
            published_by_user_id=actor_id if data.publish_immediately else None,
        )
        db.add(advisory)
        db.flush()

        AuditService.stage_activity(
            db=db,
            action="PUBLISH_OFFICIAL_ADVISORY",
            resource_type="OFFICIAL_ADVISORY",
            resource_id=advisory.id,
            user_id=actor_id,
            metadata={"district": advisory.district, "source_category": advisory.source_category, "status": advisory.publication_status},
        )
        return advisory

    @staticmethod
    def list_public_official_advisories(
        db: Session,
        district: Optional[str] = None,
        crop_id: Optional[str] = None,
    ) -> List[OfficialAdvisory]:
        now = datetime.now(timezone.utc)
        stmt = select(OfficialAdvisory).where(
            OfficialAdvisory.publication_status == "PUBLISHED",
            or_(OfficialAdvisory.effective_from.is_(None), OfficialAdvisory.effective_from <= now),
            or_(OfficialAdvisory.expires_at.is_(None), OfficialAdvisory.expires_at > now),
        )
        if district:
            stmt = stmt.where(OfficialAdvisory.district == district)
        if crop_id:
            stmt = stmt.where(OfficialAdvisory.crop_id == crop_id)
        return list(db.scalars(stmt.order_by(OfficialAdvisory.created_at.desc())).all())

    @staticmethod
    def withdraw_official_advisory(
        db: Session,
        advisory_id: str,
        reason: str,
        actor_roles: List[str],
        actor_id: str,
    ) -> OfficialAdvisory:
        from backend.app.services.audit_service import AuditService

        if "ADMIN" not in actor_roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only ADMIN may withdraw official advisories")

        advisory = db.scalars(
            select(OfficialAdvisory).where(OfficialAdvisory.id == advisory_id).with_for_update()
        ).first()
        if not advisory:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Official advisory not found")
        if advisory.publication_status == "WITHDRAWN":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Official advisory already withdrawn")

        advisory.publication_status = "WITHDRAWN"
        advisory.withdrawn_by_user_id = actor_id
        advisory.withdrawn_at = datetime.now(timezone.utc)
        advisory.withdrawal_reason = reason

        AuditService.stage_activity(
            db=db,
            action="WITHDRAW_OFFICIAL_ADVISORY",
            resource_type="OFFICIAL_ADVISORY",
            resource_id=advisory.id,
            user_id=actor_id,
            metadata={"reason": reason},
        )
        return advisory

    @staticmethod
    def supersede_official_advisory(
        db: Session,
        advisory_id: str,
        new_data: OfficialAdvisoryCreate,
        actor_roles: List[str],
        actor_id: str,
    ) -> OfficialAdvisory:
        from backend.app.services.audit_service import AuditService

        if "ADMIN" not in actor_roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only ADMIN may supersede official advisories")

        old_adv = db.scalars(
            select(OfficialAdvisory).where(OfficialAdvisory.id == advisory_id).with_for_update()
        ).first()
        if not old_adv:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Official advisory not found")
        if old_adv.publication_status == "SUPERSEDED":
            raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Official advisory already superseded")

        new_adv = RegionalPulseService.publish_official_advisory(db, new_data, actor_roles, actor_id)
        old_adv.publication_status = "SUPERSEDED"
        old_adv.superseded_by_id = new_adv.id

        AuditService.stage_activity(
            db=db,
            action="SUPERSEDE_OFFICIAL_ADVISORY",
            resource_type="OFFICIAL_ADVISORY",
            resource_id=old_adv.id,
            user_id=actor_id,
            metadata={"superseded_by_id": new_adv.id},
        )
        return new_adv
