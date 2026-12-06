"""phase07_advisories_expert_review_outbox_and_grants

Revision ID: b219a411c87e
Revises: a1089411c87d
Create Date: 2026-11-25 16:10:00.000000

"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa

from backend.app.database.rls import (
    generate_phase07_hardening_statements,
    generate_privilege_grants_ddl,
)

REQUIRED_PHASE07_ROLES = (
    "acrevia_staging_app",
    "acrevia_worker",
    "acrevia_verifier",
    "acrevia_advisory_writer",
)


def verify_required_roles_exist(bind) -> None:
    """Fail fast before applying DDL if GATE-02 roles have not been provisioned."""
    existing = {
        row[0]
        for row in bind.execute(
            sa.text("SELECT rolname FROM pg_roles WHERE rolname = ANY(:roles)"),
            {"roles": list(REQUIRED_PHASE07_ROLES)},
        ).fetchall()
    }
    missing = [role for role in REQUIRED_PHASE07_ROLES if role not in existing]
    if missing:
        raise RuntimeError(
            "GATE-02 prerequisite failure: missing required PostgreSQL roles before migration DDL: "
            + ", ".join(missing)
        )


revision: str = "b219a411c87e"
down_revision: Union[str, None] = "a1089411c87d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    if bind.dialect.name == "postgresql":
        verify_required_roles_exist(bind)
        op.execute(sa.text("CREATE EXTENSION IF NOT EXISTS vector SCHEMA public;"))

    # 1. Extend regional_signals for EXP-AUTH-01 & concurrency source_version
    with op.batch_alter_table("regional_signals") as batch_op:
        batch_op.add_column(sa.Column("created_by_user_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("reviewed_by_user_id", sa.String(length=36), nullable=True))
        batch_op.add_column(sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column("review_notes", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("source_version", sa.Integer(), server_default="1", nullable=False))

    # 2. D-01 Option B: official_advisories
    op.create_table(
        "official_advisories",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("district", sa.String(length=100), nullable=False, index=True),
        sa.Column("state", sa.String(length=100), server_default="Telangana", nullable=False),
        sa.Column("crop_id", sa.String(length=50), nullable=True, index=True),
        sa.Column("advisory_title", sa.String(length=200), nullable=False),
        sa.Column("advisory_body", sa.Text(), nullable=False),
        sa.Column("recommended_action", sa.Text(), nullable=False),
        sa.Column("source_category", sa.String(length=64), server_default="PLATFORM_ADMINISTRATOR_BROADCAST", nullable=False),
        sa.Column("publication_status", sa.String(length=32), server_default="DRAFT", nullable=False, index=True),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("issuing_agency", sa.String(length=150), nullable=True),
        sa.Column("source_url", sa.String(length=500), nullable=True),
        sa.Column("gazette_id", sa.String(length=100), nullable=True),
        sa.Column("verification_doc_hash", sa.String(length=128), nullable=True),
        sa.Column("published_by_user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("withdrawn_by_user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("withdrawn_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("withdrawal_reason", sa.Text(), nullable=True),
        sa.Column("superseded_by_id", sa.String(length=36), sa.ForeignKey("official_advisories.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    # 3. D-03 EXP-AUTH-01: expert_district_assignments
    op.create_table(
        "expert_district_assignments",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("expert_profile_id", sa.String(length=36), sa.ForeignKey("expert_profiles.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("district", sa.String(length=100), nullable=False, index=True),
        sa.Column("state", sa.String(length=100), server_default="Telangana", nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("assigned_by_user_id", sa.String(length=36), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("uq_expert_user_district", "expert_district_assignments", ["user_id", "district"], unique=True)

    # 4. Concurrency transactional outbox: provenance_outbox_events
    op.create_table(
        "provenance_outbox_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column("entity_type", sa.String(length=50), nullable=False, index=True),
        sa.Column("entity_id", sa.String(length=36), nullable=False, index=True),
        sa.Column("district", sa.String(length=100), nullable=True),
        sa.Column("event_type", sa.String(length=64), nullable=False),
        sa.Column("idempotency_key", sa.String(length=128), nullable=False, unique=True),
        sa.Column("status", sa.String(length=32), server_default="PENDING", nullable=False, index=True),
        sa.Column("attempts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )

    if bind.dialect.name == "postgresql":
        # Enforce ON DELETE RESTRICT on regional_signal_evidences.signal_id
        op.execute(sa.text("""
            ALTER TABLE public.regional_signal_evidences
            DROP CONSTRAINT IF EXISTS regional_signal_evidences_signal_id_fkey;
        """))
        op.execute(sa.text("""
            ALTER TABLE public.regional_signal_evidences
            ADD CONSTRAINT regional_signal_evidences_signal_id_fkey
            FOREIGN KEY (signal_id) REFERENCES public.regional_signals(id) ON DELETE RESTRICT;
        """))

        for stmt in generate_privilege_grants_ddl("acrevia_staging_app").strip().split(";"):
            cleaned = stmt.strip()
            if cleaned:
                op.execute(sa.text(cleaned))

        for stmt in generate_phase07_hardening_statements():
            cleaned = stmt.strip()
            if cleaned:
                op.execute(sa.text(cleaned))


def downgrade() -> None:
    """
    Fail-closed downgrade: drops Phase 07 additions without disabling RLS
    or restoring cascade deletion on regional_signal_evidences.
    """
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_audit_logs_append_only ON public.audit_logs;"))
        op.execute(sa.text("DROP FUNCTION IF EXISTS public.prevent_audit_log_mutation();"))
        op.execute(sa.text("DROP TRIGGER IF EXISTS trg_regional_signal_evidences_append_only ON public.regional_signal_evidences;"))
        op.execute(sa.text("DROP FUNCTION IF EXISTS public.prevent_regional_signal_evidence_mutation();"))
        op.execute(sa.text("DROP FUNCTION IF EXISTS public.verify_regional_signal_provenance(VARCHAR(36));"))

    op.drop_table("provenance_outbox_events")
    op.drop_index("uq_expert_user_district", table_name="expert_district_assignments")
    op.drop_table("expert_district_assignments")
    op.drop_table("official_advisories")

    with op.batch_alter_table("regional_signals") as batch_op:
        batch_op.drop_column("source_version")
        batch_op.drop_column("review_notes")
        batch_op.drop_column("reviewed_at")
        batch_op.drop_column("reviewed_by_user_id")
        batch_op.drop_column("created_by_user_id")
