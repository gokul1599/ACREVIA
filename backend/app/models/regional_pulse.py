"""
ACREVIA - Regional Pulse & Intelligence Models.
Pillar F: Privacy-preserving regional agricultural signal aggregation, evidence verification, and outbreak claim suppression.
"""

from datetime import date, datetime, timezone
import uuid
from typing import List, Optional
from sqlalchemy import String, Text, Boolean, Integer, Date, DateTime, ForeignKey, Index
from sqlalchemy.orm import Mapped, mapped_column, relationship

from backend.app.database.base import Base, TimestampMixin


class RegionalSignal(Base, TimestampMixin):
    __tablename__ = "regional_signals"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    district: Mapped[str] = mapped_column(String(100), index=True, nullable=False)  # Warangal, Khammam, Suryapet, Karimnagar, Adilabad
    state: Mapped[str] = mapped_column(String(100), default="Telangana", nullable=False)
    crop_id: Mapped[str] = mapped_column(String(50), index=True, nullable=False)  # cotton, rice, chilli

    signal_category: Mapped[str] = mapped_column(String(50), nullable=False)  # OBSERVATION_SURGE, WEATHER_EXPOSURE, PEST_INQUIRIES, ADVISORY_ALERT, SATELLITE_VEGETATION_CHANGE
    signal_title: Mapped[str] = mapped_column(String(200), nullable=False)
    signal_summary: Mapped[str] = mapped_column(Text, nullable=False)
    confidence_tier: Mapped[str] = mapped_column(String(50), nullable=False)  # FARMER_REPORT, MULTIPLE_INDEPENDENT, AI_ASSISTED, EXPERT_REVIEWED, OFFICIAL_ADVISORY
    source_observation_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    distinct_farms_count: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_outbreak_claim_suppressed: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    validation_status: Mapped[str] = mapped_column(String(50), default="UNVALIDATED_OBSERVATION", nullable=False)  # UNVALIDATED_OBSERVATION, PENDING_EXPERT_REVIEW, EXPERT_CONFIRMED, REJECTED_BY_EXPERT, SUPPRESSED_INSUFFICIENT_PROVENANCE, OFFICIAL_ALERT
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)
    observed_start_date: Mapped[date] = mapped_column(Date, nullable=False)
    observed_end_date: Mapped[date] = mapped_column(Date, nullable=False)
    created_by_user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_by_user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    review_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    source_version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)

    # Relationships (append-only protection: prevent ORM delete-orphan cascade)
    evidences: Mapped[List["RegionalSignalEvidence"]] = relationship(
        "RegionalSignalEvidence",
        back_populates="signal",
        cascade="save-update, merge",
        passive_deletes="all",
    )

    __table_args__ = (
        Index("ix_reg_signal_dist_crop", "district", "crop_id"),
    )


class RegionalSignalEvidence(Base):
    __tablename__ = "regional_signal_evidences"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    signal_id: Mapped[str] = mapped_column(String(36), ForeignKey("regional_signals.id", ondelete="RESTRICT"), index=True, nullable=False)

    evidence_type: Mapped[str] = mapped_column(String(50), nullable=False)  # OBSERVATION_REF, RISKCAST_ALERT, EXPERT_CASE_REF, SATELLITE_INDEX
    evidence_reference_id: Mapped[str] = mapped_column(String(100), nullable=False)
    evidence_notes: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), nullable=False)

    # Relationships
    signal: Mapped["RegionalSignal"] = relationship("RegionalSignal", back_populates="evidences")


class OfficialAdvisory(Base, TimestampMixin):
    """
    D-01 Option B: Dedicated table for zero-telemetry administrative / official advisories,
    completely separated from telemetry-derived RegionalSignal rows.
    """
    __tablename__ = "official_advisories"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    district: Mapped[str] = mapped_column(String(100), index=True, nullable=False)
    state: Mapped[str] = mapped_column(String(100), default="Telangana", nullable=False)
    crop_id: Mapped[Optional[str]] = mapped_column(String(50), index=True, nullable=True)
    advisory_title: Mapped[str] = mapped_column(String(200), nullable=False)
    advisory_body: Mapped[str] = mapped_column(Text, nullable=False)
    recommended_action: Mapped[str] = mapped_column(Text, nullable=False)

    # D-02 Canonical 4-category taxonomy
    source_category: Mapped[str] = mapped_column(
        String(64),
        default="PLATFORM_ADMINISTRATOR_BROADCAST",
        nullable=False,
    )
    publication_status: Mapped[str] = mapped_column(
        String(32),
        default="DRAFT",
        index=True,
        nullable=False,
    )  # DRAFT, PUBLISHED, WITHDRAWN, SUPERSEDED
    effective_from: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)

    # D-02 Option C GA provenance fields (nullable during Pilot)
    issuing_agency: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    source_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    gazette_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    verification_doc_hash: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)

    # Audit & lifecycle attribution
    published_by_user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    withdrawn_by_user_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    withdrawn_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    withdrawal_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    superseded_by_id: Mapped[Optional[str]] = mapped_column(String(36), ForeignKey("official_advisories.id", ondelete="SET NULL"), nullable=True)

    __table_args__ = (
        Index("ix_official_advisories_pub_dist", "publication_status", "district"),
    )


class ProvenanceOutboxEvent(Base, TimestampMixin):
    """
    Transactional outbox for provenance invalidation/revalidation when
    underlying Farm, Observation, or RiskAlert state changes.
    """
    __tablename__ = "provenance_outbox_events"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=lambda: str(uuid.uuid4()))
    entity_type: Mapped[str] = mapped_column(String(50), index=True, nullable=False)  # FARM, OBSERVATION, RISK_ALERT
    entity_id: Mapped[str] = mapped_column(String(36), index=True, nullable=False)
    district: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    event_type: Mapped[str] = mapped_column(String(64), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="PENDING", index=True, nullable=False)  # PENDING, PROCESSED, FAILED
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    processed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
