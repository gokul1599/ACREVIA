"""
ACREVIA - Phase 07 Tier B Offline Implementation Tests.
Verifies D-01 official_advisories, D-02 taxonomy, D-03 EXP-AUTH-01,
transactional outbox, evidence append-only/cascade restriction,
Phase 07 hardening DDL, and credential exposure closure.
"""

from datetime import date, datetime, timedelta, timezone
from pathlib import Path
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.database.base import Base
from backend.app.database.rls import (
    TABLE_CLASSIFICATION,
    PRIVILEGE_CROSSWALK,
    TableCategory,
    generate_rls_ddl,
    generate_phase07_hardening_ddl,
    generate_phase07_hardening_statements,
)
from backend.app.core.config import Settings
from backend.app.models.user import User, Role
from backend.app.models.farm import Farm
from backend.app.models.expert_profile import ExpertProfile, ExpertDistrictAssignment
from backend.app.models.regional_pulse import (
    RegionalSignal,
    RegionalSignalEvidence,
    OfficialAdvisory,
    ProvenanceOutboxEvent,
)
from backend.app.schemas.regional_pulse import (
    OfficialAdvisoryCreate,
    OfficialAdvisoryPublicResponse,
    RegionalSignalCreate,
)
from backend.app.schemas.farm import FarmUpdateRequest
from backend.app.services.regional_pulse_service import RegionalPulseService
from backend.app.services.farm_service import FarmService


@pytest.fixture()
def db_session():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def _create_user(db, user_id: str, email: str, role_id: str = "FARMER") -> User:
    role = db.get(Role, role_id)
    if not role:
        role = Role(id=role_id, description=role_id)
        db.add(role)
    user = User(id=user_id, phone=user_id, email=email, full_name=email, hashed_password="x", is_active=True)
    user.roles.append(role)
    db.add(user)
    db.flush()
    return user


def test_d01_official_advisories_lifecycle_and_public_projection(db_session):
    _create_user(db_session, "admin-1", "admin@acrevia.test", "ADMIN")

    published = RegionalPulseService.publish_official_advisory(
        db_session,
        data=OfficialAdvisoryCreate(
            district="Warangal",
            crop_id="cotton",
            advisory_title="Bolworm Trap Advisory",
            advisory_body="Install pheromone traps.",
            recommended_action="Monitor 5 traps per acre.",
            publish_immediately=True,
        ),
        actor_roles=["ADMIN"],
        actor_id="admin-1",
    )
    draft = RegionalPulseService.publish_official_advisory(
        db_session,
        data=OfficialAdvisoryCreate(
            district="Warangal",
            advisory_title="Draft Notice",
            advisory_body="Internal draft.",
            recommended_action="Wait.",
            publish_immediately=False,
        ),
        actor_roles=["ADMIN"],
        actor_id="admin-1",
    )
    expired = RegionalPulseService.publish_official_advisory(
        db_session,
        data=OfficialAdvisoryCreate(
            district="Warangal",
            advisory_title="Expired Notice",
            advisory_body="Old.",
            recommended_action="Ignore.",
            expires_at=datetime.now(timezone.utc) - timedelta(hours=1),
            publish_immediately=True,
        ),
        actor_roles=["ADMIN"],
        actor_id="admin-1",
    )
    db_session.commit()

    public_list = RegionalPulseService.list_public_official_advisories(db_session, district="Warangal")
    assert [a.id for a in public_list] == [published.id]
    dto = OfficialAdvisoryPublicResponse.model_validate(public_list[0]).model_dump()
    assert "published_by_user_id" not in dto

    RegionalPulseService.withdraw_official_advisory(
        db_session, published.id, "Corrected", ["ADMIN"], "admin-1"
    )
    db_session.commit()
    assert RegionalPulseService.list_public_official_advisories(db_session, district="Warangal") == []


def test_d03_expert_review_exp_auth_01_and_conflict(db_session):
    _create_user(db_session, "res-1", "res@acrevia.test", "RESEARCHER")
    _create_user(db_session, "exp-1", "exp1@acrevia.test", "AGRICULTURAL_EXPERT")

    profile = ExpertProfile(
        id="prof-1",
        user_id="exp-1",
        highest_degree="Ph.D. Agronomy",
        institution="PJTSAU",
        verification_status="APPROVED",
    )
    db_session.add(profile)
    db_session.add(
        ExpertDistrictAssignment(
            id="assign-1",
            expert_profile_id="prof-1",
            user_id="exp-1",
            district="Warangal",
            is_active=True,
        )
    )

    sig = RegionalSignal(
        id="sig-1",
        district="Warangal",
        crop_id="cotton",
        signal_category="OBSERVATION_SURGE",
        signal_title="Leaf Spot Cluster",
        signal_summary="Observed in 3 plots.",
        confidence_tier="EXPERT_REVIEWED",
        source_observation_count=3,
        distinct_farms_count=3,
        is_outbreak_claim_suppressed=False,
        validation_status="UNVALIDATED_OBSERVATION",
        recommended_action="Inspect lower leaves.",
        observed_start_date=date(2026, 11, 1),
        observed_end_date=date(2026, 11, 10),
        created_by_user_id="res-1",
    )
    db_session.add(sig)
    db_session.commit()

    # Self-review blocked
    with pytest.raises(HTTPException) as exc_self:
        RegionalPulseService.review_signal(db_session, "sig-1", "res-1", ["AGRICULTURAL_EXPERT", "ADMIN"], "APPROVE")
    assert exc_self.value.status_code == 403

    # Valid expert review succeeds
    reviewed = RegionalPulseService.review_signal(
        db_session, "sig-1", "exp-1", ["AGRICULTURAL_EXPERT"], "APPROVE", "Verified field notes."
    )
    assert reviewed.validation_status == "EXPERT_CONFIRMED"
    assert reviewed.reviewed_by_user_id == "exp-1"

    # Double review raises 409 Conflict
    with pytest.raises(HTTPException) as exc_dup:
        RegionalPulseService.review_signal(db_session, "sig-1", "exp-1", ["AGRICULTURAL_EXPERT"], "APPROVE")
    assert exc_dup.value.status_code == 409


def test_recover_suppressed_signal_does_not_leak_count(db_session):
    _create_user(db_session, "admin-1", "admin@acrevia.test", "ADMIN")
    sig = RegionalSignal(
        id="sig-sup",
        district="Khammam",
        crop_id="chilli",
        signal_category="OBSERVATION_SURGE",
        signal_title="Thrips",
        signal_summary="Summary",
        confidence_tier="MULTIPLE_INDEPENDENT",
        source_observation_count=1,
        distinct_farms_count=1,
        is_outbreak_claim_suppressed=True,
        validation_status="SUPPRESSED_INSUFFICIENT_PROVENANCE",
        recommended_action="Scout.",
        observed_start_date=date(2026, 11, 1),
        observed_end_date=date(2026, 11, 10),
    )
    db_session.add(sig)
    db_session.commit()

    with pytest.raises(HTTPException) as exc:
        RegionalPulseService.recover_suppressed_signal(db_session, "sig-sup", ["ADMIN"], "admin-1")
    assert exc.value.status_code == 400
    assert "(0)" not in exc.value.detail and "(1)" not in exc.value.detail and "(2)" not in exc.value.detail


def test_farm_update_stages_provenance_outbox_event(db_session):
    farmer = _create_user(db_session, "farmer-1", "farmer@acrevia.test", "FARMER")
    farm = Farm(
        id="farm-1",
        owner_id=farmer.id,
        name="Green Acres",
        district="Warangal",
        mandal="Hanamkonda",
        village="Kazipet",
        total_acreage=2.0,
    )
    db_session.add(farm)
    db_session.commit()

    FarmService.update_farm(
        farm_id="farm-1",
        data=FarmUpdateRequest(district="Khammam"),
        user=farmer,
        db=db_session,
    )
    events = db_session.query(ProvenanceOutboxEvent).all()
    assert len(events) == 1
    assert events[0].entity_type == "FARM"
    assert events[0].event_type == "FARM_LOCATION_UPDATED"


def test_evidence_cascade_restriction_and_phase07_ddl():
    rel = RegionalSignal.evidences.property
    assert "delete-orphan" not in rel.cascade
    fk = list(RegionalSignalEvidence.__table__.c.signal_id.foreign_keys)[0]
    assert fk.ondelete == "RESTRICT"

    ddl = generate_phase07_hardening_ddl()
    assert "ALTER TABLE public.official_advisories FORCE ROW LEVEL SECURITY;" in ddl
    assert "REVOKE DELETE ON TABLE public.regional_signals FROM acrevia_staging_app, acrevia_worker;" in ddl
    assert "REVOKE UPDATE, DELETE ON TABLE public.regional_signal_evidences FROM acrevia_staging_app, acrevia_worker;" in ddl
    assert "trg_regional_signal_evidences_append_only" in ddl
    assert "ALTER FUNCTION public.verify_regional_signal_provenance(VARCHAR(36)) OWNER TO acrevia_verifier;" in ddl
    assert "GRANT EXECUTE ON FUNCTION public.verify_regional_signal_provenance(VARCHAR(36)) TO acrevia_worker;" in ddl


def test_credential_exposure_closed_in_frontend_db_ts():
    content = Path("frontend/lib/server/db.ts").read_text(encoding="utf-8")
    assert "ep-muddy-mode" not in content
    assert "npg_" not in content
    assert "DATABASE_URL environment variable is required" in content


def test_hardening_statements_intact_plpgsql_and_balanced_dollars():
    stmts = generate_phase07_hardening_statements()
    assert len(stmts) > 0
    assert all(s.strip() for s in stmts)

    fn_stmts = [s for s in stmts if "CREATE OR REPLACE FUNCTION" in s]
    assert len(fn_stmts) == 3
    for fn in fn_stmts:
        assert fn.count("$$") == 2
        assert ";" in fn.split("$$")[1]  # internal semicolons preserved intact

    trg_stmts = [s for s in stmts if "CREATE TRIGGER" in s]
    assert len(trg_stmts) == 2
    assert "trg_regional_signal_evidences_append_only" in trg_stmts[0]
    assert "trg_audit_logs_append_only" in trg_stmts[1]


def test_verifier_security_and_restrictive_rls_scope():
    stmts = generate_phase07_hardening_statements()
    verifier_fn = [s for s in stmts if "verify_regional_signal_provenance" in s and "CREATE OR REPLACE FUNCTION" in s][0]
    assert "SECURITY DEFINER" in verifier_fn
    assert "SET search_path = public, pg_temp" in verifier_fn
    assert "CURRENT_USER::text <> 'acrevia_verifier'" in verifier_fn
    assert "set_config('app.verifier_signal_id', p_signal_id, true)" in verifier_fn
    assert "o.created_at::date >= v_start AND o.created_at::date <= v_end" in verifier_fn
    assert "ra.created_at::date >= v_start AND ra.created_at::date <= v_end" in verifier_fn

    joined = "\n".join(stmts)
    assert "REVOKE ALL ON FUNCTION public.verify_regional_signal_provenance(VARCHAR(36)) FROM PUBLIC;" in joined
    assert "GRANT EXECUTE ON FUNCTION public.verify_regional_signal_provenance(VARCHAR(36)) TO acrevia_worker;" in joined
    assert "GRANT SELECT ON TABLE public.regional_signals, public.regional_signal_evidences, public.observations, public.risk_alerts, public.farms TO acrevia_verifier;" in joined

    for tbl in ("farms", "observations", "risk_alerts"):
        ddl = generate_rls_ddl(tbl, TableCategory.TENANT_DIRECT, "id" if tbl == "farms" else "farm_id")
        assert "CURRENT_USER::text = 'acrevia_verifier'" in ddl
        assert "app.verifier_signal_id" in ddl


def test_expert_district_assignments_not_self_writable():
    assert TABLE_CLASSIFICATION["expert_district_assignments"]["category"] != TableCategory.USER_OWNED
    priv = PRIVILEGE_CROSSWALK["expert_district_assignments"]
    assert priv["SELECT"] is True
    assert priv["INSERT"] is False
    assert priv["UPDATE"] is False
    assert priv["DELETE"] is False

    ddl = generate_rls_ddl("expert_district_assignments", TableCategory.SHARED_REFERENCE, "user_id")
    assert "expert_district_assignments_admin_write_policy" in ddl
    assert "SESSION_USER::text IN ('neondb_owner', 'acrevia_admin')" in ddl


def test_official_advisories_column_select_and_public_revoke():
    stmts = generate_phase07_hardening_statements()
    revoke_idx = next(i for i, s in enumerate(stmts) if "REVOKE ALL ON TABLE public.official_advisories FROM PUBLIC, acrevia_staging_app" in s)
    grant_idx = next(i for i, s in enumerate(stmts) if "GRANT SELECT (" in s and "official_advisories TO acrevia_staging_app" in s)
    assert revoke_idx < grant_idx


def test_config_fail_closed_in_staging_and_production():
    # Development & test remain functional
    dev = Settings(ENVIRONMENT="development")
    assert dev.ENVIRONMENT == "development"

    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="invalid_env")
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="production", DATABASE_URL="sqlite:///./bad.db", JWT_SECRET_KEY="x" * 40, DEBUG=False, RATE_LIMIT_FAIL_MODE="fail_closed")
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="staging", DATABASE_URL="postgresql://u:p@h/db", JWT_SECRET_KEY="acrevia-dev-secret-key-change-in-production-0123456789abcdef", DEBUG=False, RATE_LIMIT_FAIL_MODE="fail_closed")
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="production", DATABASE_URL="postgresql://u:p@h/db", JWT_SECRET_KEY="s" * 40, DEBUG=True, RATE_LIMIT_FAIL_MODE="fail_closed")
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="production", DATABASE_URL="postgresql://u:p@h/db", JWT_SECRET_KEY="s" * 40, DEBUG=False, RATE_LIMIT_FAIL_MODE="fail_open")

    prod = Settings(ENVIRONMENT="production", DATABASE_URL="postgresql://u:p@h/db", JWT_SECRET_KEY="s" * 40, DEBUG=False, RATE_LIMIT_FAIL_MODE="fail_closed")
    assert prod.ENVIRONMENT == "production"


def test_migration_b219a411c87e_role_prereq_and_no_naive_split():
    import importlib.util
    mig_path = Path("backend/app/database/migrations/versions/b219a411c87e_phase07_advisories_expert_review_outbox_and_grants.py")
    spec = importlib.util.spec_from_file_location("b219a411c87e", mig_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert set(mod.REQUIRED_PHASE07_ROLES) == {
        "acrevia_staging_app",
        "acrevia_worker",
        "acrevia_verifier",
        "acrevia_advisory_writer",
    }

    class FakeBind:
        def execute(self, *args, **kwargs):
            class Res:
                def fetchall(self):
                    return [("acrevia_staging_app",)]
            return Res()

    with pytest.raises(RuntimeError, match="GATE-02 prerequisite failure"):
        mod.verify_required_roles_exist(FakeBind())

    src = mig_path.read_text(encoding="utf-8")
    assert "generate_phase07_hardening_statements()" in src
    assert 'generate_phase07_hardening_ddl()' not in src


def test_user_roles_not_self_writable_and_public_registration_farmer_only():
    assert TABLE_CLASSIFICATION["user_roles"]["category"] != TableCategory.USER_OWNED
    priv = PRIVILEGE_CROSSWALK["user_roles"]
    assert priv["SELECT"] is True
    assert priv["INSERT"] is False
    assert priv["UPDATE"] is False
    assert priv["DELETE"] is False

    ddl = generate_rls_ddl("user_roles", TableCategory.SHARED_REFERENCE, "user_id")
    assert "user_roles_admin_write_policy" in ddl
    assert "SESSION_USER::text IN ('neondb_owner', 'acrevia_admin')" in ddl

    from backend.app.services.auth_service import AuthService
    from backend.app.schemas.auth import UserRegisterRequest
    from backend.app.core.exceptions import AuthorizationException

    for bad_role in ("AGRICULTURAL_EXPERT", "RESEARCHER"):
        req = UserRegisterRequest(
            phone="9876543210",
            full_name="Test User",
            password="StrongPassword123",
            role=bad_role,
        )
        with pytest.raises(AuthorizationException):
            AuthService.register_user(None, req)

    ts_reg = Path("frontend/app/api/v1/auth/register/route.ts").read_text(encoding="utf-8")
    assert 'if (role !== "FARMER")' in ts_reg
    assert "status: 403" in ts_reg


def test_audit_logs_append_only_ddl_and_trigger():
    stmts = generate_phase07_hardening_statements()
    joined = "\n".join(stmts)
    assert "REVOKE UPDATE, DELETE, TRUNCATE ON TABLE public.audit_logs FROM PUBLIC, acrevia_staging_app, acrevia_worker, acrevia_verifier, acrevia_advisory_writer;" in joined
    assert "GRANT SELECT, INSERT ON TABLE public.audit_logs TO acrevia_staging_app;" in joined
    assert "CREATE OR REPLACE FUNCTION public.prevent_audit_log_mutation()" in joined
    assert "trg_audit_logs_append_only" in joined
    assert "BEFORE UPDATE OR DELETE ON public.audit_logs" in joined


def test_config_rejects_missing_environment_when_not_pytest(monkeypatch):
    with pytest.raises(ValueError):
        Settings(ENVIRONMENT="")
    monkeypatch.delenv("ACREVIA_ENV", raising=False)
    # Explicit development continues to work
    dev = Settings(ENVIRONMENT="development")
    assert dev.ENVIRONMENT == "development"


def test_outbox_consumer_retries_dead_letter_and_idempotency(monkeypatch):
    from unittest.mock import MagicMock
    from contextlib import nullcontext

    ev = ProvenanceOutboxEvent(
        id="ev-1",
        entity_type="OBSERVATION",
        entity_id="obs-1",
        event_type="OBSERVATION_CREATED",
        idempotency_key="k-1",
        status="PENDING",
        attempts=0,
    )

    mock_db = MagicMock()
    mock_db.get_bind.return_value = None
    mock_db.begin_nested.side_effect = lambda: nullcontext()
    mock_db.scalars.side_effect = [
        MagicMock(all=lambda: [ev]),
        MagicMock(all=lambda: ["sig-1"]),
    ]

    called_signals = []
    monkeypatch.setattr(
        RegionalPulseService,
        "revalidate_signal_provenance",
        staticmethod(lambda db, sid: called_signals.append(sid) or True),
    )

    stats = RegionalPulseService.process_provenance_outbox(mock_db, batch_size=50, max_attempts=3)
    assert stats == {"claimed": 1, "processed": 1, "retried": 0, "dead_lettered": 0}
    assert ev.status == "PROCESSED"
    assert ev.attempts == 1
    assert ev.processed_at is not None
    assert called_signals == ["sig-1"]
    mock_db.commit.assert_not_called()

    # Failure path transitions to DEAD_LETTER at max_attempts=3
    ev_fail = ProvenanceOutboxEvent(
        id="ev-2",
        entity_type="OBSERVATION",
        entity_id="obs-2",
        event_type="OBSERVATION_CREATED",
        idempotency_key="k-2",
        status="PENDING",
        attempts=2,
    )
    mock_db2 = MagicMock()
    mock_db2.get_bind.return_value = None
    mock_db2.begin_nested.side_effect = lambda: nullcontext()
    mock_db2.scalars.side_effect = [
        MagicMock(all=lambda: [ev_fail]),
        MagicMock(all=lambda: ["sig-2"]),
    ]
    monkeypatch.setattr(
        RegionalPulseService,
        "revalidate_signal_provenance",
        staticmethod(lambda db, sid: (_ for _ in ()).throw(RuntimeError("db failure"))),
    )
    stats_fail = RegionalPulseService.process_provenance_outbox(mock_db2, batch_size=50, max_attempts=3)
    assert stats_fail == {"claimed": 1, "processed": 0, "retried": 0, "dead_lettered": 1}
    assert ev_fail.status == "DEAD_LETTER"
    assert ev_fail.attempts == 3
    assert "db failure" in ev_fail.last_error


def test_verify_approved_expert_accreditation_and_district_guard():
    from unittest.mock import MagicMock
    from backend.app.security.dependencies import verify_approved_expert

    # Admin bypasses profile/district checks
    mock_db_admin = MagicMock()
    verify_approved_expert(mock_db_admin, "admin-1", ["ADMIN"], district="Warangal")

    # Pending/rejected/revoked expert rejected
    for bad_status in ("APPLICATION_SUBMITTED", "UNDER_REVIEW", "REJECTED", "SUSPENDED", "REVOKED"):
        mock_db = MagicMock()
        mock_db.scalars.return_value.first.return_value = ExpertProfile(
            id="p-1",
            user_id="exp-1",
            highest_degree="M.Sc.",
            institution="PJTSAU",
            verification_status=bad_status,
        )
        with pytest.raises(HTTPException) as exc:
            verify_approved_expert(mock_db, "exp-1", ["AGRICULTURAL_EXPERT"])
        assert exc.value.status_code == 403

    # Approved expert without district assignment rejected when district is required
    mock_db_no_dist = MagicMock()
    mock_db_no_dist.scalars.side_effect = [
        MagicMock(first=lambda: ExpertProfile(
            id="p-1", user_id="exp-1", highest_degree="M.Sc.", institution="PJTSAU", verification_status="APPROVED"
        )),
        MagicMock(first=lambda: None),
    ]
    with pytest.raises(HTTPException) as exc_dist:
        verify_approved_expert(mock_db_no_dist, "exp-1", ["AGRICULTURAL_EXPERT"], district="Khammam")
    assert exc_dist.value.status_code == 403

    # Approved expert with matching active district assignment allowed
    mock_db_ok = MagicMock()
    mock_db_ok.scalars.side_effect = [
        MagicMock(first=lambda: ExpertProfile(
            id="p-1", user_id="exp-1", highest_degree="M.Sc.", institution="PJTSAU", verification_status="APPROVED"
        )),
        MagicMock(first=lambda: ExpertDistrictAssignment(
            id="a-1", expert_profile_id="p-1", user_id="exp-1", district="Warangal", is_active=True
        )),
    ]
    verify_approved_expert(mock_db_ok, "exp-1", ["AGRICULTURAL_EXPERT"], district="Warangal")

    # Non-expert role rejected
    with pytest.raises(HTTPException) as exc_role:
        verify_approved_expert(MagicMock(), "farmer-1", ["FARMER"])
    assert exc_role.value.status_code == 403


def test_expertconnect_claim_case_atomic_and_idempotent():
    from unittest.mock import MagicMock
    from backend.app.models.expert_case import ExpertReviewCase
    from backend.app.services.expertconnect.expert_service import ExpertConnectService
    from backend.app.core.exceptions import ValidationException

    exp1 = User(id="exp-1", email="e1@test", full_name="E1", hashed_password="x", is_active=True)
    exp1.roles = [Role(id="AGRICULTURAL_EXPERT", description="exp")]
    exp2 = User(id="exp-2", email="e2@test", full_name="E2", hashed_password="x", is_active=True)
    exp2.roles = [Role(id="AGRICULTURAL_EXPERT", description="exp")]

    approved_prof = ExpertProfile(id="p1", user_id="exp-1", highest_degree="M.Sc.", institution="PJTSAU", verification_status="APPROVED")

    # 1. First claim succeeds (rowcount == 1)
    case_queued = ExpertReviewCase(id="case-1", observation_id="obs-1", farm_id="f1", crop_id="cotton", status="QUEUED", assigned_expert_id=None)
    db1 = MagicMock()
    db1.scalars.return_value.first.return_value = approved_prof
    db1.get.return_value = case_queued
    db1.execute.return_value = MagicMock(rowcount=1)
    claimed = ExpertConnectService.claim_case("case-1", exp1, db1, auto_commit=False)
    assert claimed is case_queued
    db1.flush.assert_called_once()
    db1.commit.assert_not_called()

    # 2. Same-expert retry is idempotent
    case_assigned = ExpertReviewCase(id="case-1", observation_id="obs-1", farm_id="f1", crop_id="cotton", status="ASSIGNED", assigned_expert_id="exp-1")
    db_retry = MagicMock()
    db_retry.scalars.return_value.first.return_value = approved_prof
    db_retry.get.return_value = case_assigned
    assert ExpertConnectService.claim_case("case-1", exp1, db_retry) is case_assigned
    db_retry.execute.assert_not_called()

    # 3. Concurrent loser (rowcount == 0, refreshed assigned to exp-1) raises ValidationException without overwriting
    db_race = MagicMock()
    db_race.scalars.return_value.first.return_value = ExpertProfile(id="p2", user_id="exp-2", highest_degree="M.Sc.", institution="PJTSAU", verification_status="APPROVED")
    db_race.get.side_effect = [case_queued, case_assigned]
    db_race.execute.return_value = MagicMock(rowcount=0)
    with pytest.raises(ValidationException):
        ExpertConnectService.claim_case("case-1", exp2, db_race)
    assert case_assigned.assigned_expert_id == "exp-1"


def test_diagnosis_submit_expert_review_prevents_overwrite():
    from unittest.mock import MagicMock
    from sqlalchemy.exc import IntegrityError
    from backend.app.models.diagnosis import DiagnosisRequest, ExpertReview
    from backend.app.schemas.diagnosis import ExpertReviewCreateRequest
    from backend.app.services.diagnosis_service import DiagnosisService

    exp2 = User(id="exp-2", email="e2@test", full_name="E2", hashed_password="x", is_active=True)
    exp2.roles = [Role(id="AGRICULTURAL_EXPERT", description="exp")]
    approved_prof = ExpertProfile(id="p2", user_id="exp-2", highest_degree="M.Sc.", institution="PJTSAU", verification_status="APPROVED")
    diag = DiagnosisRequest(id="diag-1", observation_id="obs-1", status="COMPLETED")
    existing_review = ExpertReview(
        id="rev-1", diagnosis_request_id="diag-1", expert_id="exp-1", status="CONFIRMED", verified_class_id="leaf_spot"
    )
    req = ExpertReviewCreateRequest(status="OVERRIDDEN", verified_class_id="healthy", expert_notes="overwrite attempt")

    db_dup = MagicMock()
    db_dup.scalars.side_effect = [
        MagicMock(first=lambda: approved_prof),
        MagicMock(first=lambda: diag),
        MagicMock(first=lambda: existing_review),
    ]
    with pytest.raises(HTTPException) as exc_dup:
        DiagnosisService.submit_expert_review("diag-1", req, exp2, db_dup)
    assert exc_dup.value.status_code == 409
    assert existing_review.expert_id == "exp-1"
    assert existing_review.status == "CONFIRMED"

    # Concurrent insert IntegrityError inside savepoint maps to 409 Conflict without rolling back outer session
    from contextlib import nullcontext
    db_race = MagicMock()
    db_race.scalars.side_effect = [
        MagicMock(first=lambda: approved_prof),
        MagicMock(first=lambda: diag),
        MagicMock(first=lambda: None),
    ]
    db_race.begin_nested.side_effect = lambda: nullcontext()
    db_race.flush.side_effect = IntegrityError("stmt", {}, Exception("unique violation"))
    with pytest.raises(HTTPException) as exc_race:
        DiagnosisService.submit_expert_review("diag-1", req, exp2, db_race)
    assert exc_race.value.status_code == 409
    db_race.rollback.assert_not_called()
    db_race.commit.assert_not_called()


def test_diagnosis_review_and_audit_atomic_commit_and_failure(monkeypatch):
    from unittest.mock import MagicMock
    from contextlib import nullcontext
    from backend.app.models.diagnosis import DiagnosisRequest
    from backend.app.schemas.diagnosis import ExpertReviewCreateRequest
    from backend.app.services.diagnosis_service import DiagnosisService
    from backend.app.services.audit_service import AuditService

    exp = User(id="exp-1", email="e1@test", full_name="E1", hashed_password="x", is_active=True)
    exp.roles = [Role(id="AGRICULTURAL_EXPERT", description="exp")]
    approved_prof = ExpertProfile(id="p1", user_id="exp-1", highest_degree="M.Sc.", institution="PJTSAU", verification_status="APPROVED")
    diag = DiagnosisRequest(id="diag-1", observation_id="obs-1", status="PENDING")
    req = ExpertReviewCreateRequest(status="CONFIRMED", verified_class_id="leaf_spot", expert_notes="ok")

    staged = []
    monkeypatch.setattr(AuditService, "stage_activity", staticmethod(lambda **kw: staged.append(kw)))

    db_ok = MagicMock()
    db_ok.scalars.side_effect = [
        MagicMock(first=lambda: approved_prof),
        MagicMock(first=lambda: diag),
        MagicMock(first=lambda: None),
    ]
    db_ok.begin_nested.side_effect = lambda: nullcontext()
    DiagnosisService.submit_expert_review("diag-1", req, exp, db_ok, auto_commit=True)
    assert len(staged) == 1
    db_ok.commit.assert_called_once()

    # Audit staging failure prevents commit
    monkeypatch.setattr(AuditService, "stage_activity", staticmethod(lambda **kw: (_ for _ in ()).throw(RuntimeError("audit fail"))))
    db_fail = MagicMock()
    db_fail.scalars.side_effect = [
        MagicMock(first=lambda: approved_prof),
        MagicMock(first=lambda: diag),
        MagicMock(first=lambda: None),
    ]
    db_fail.begin_nested.side_effect = lambda: nullcontext()
    with pytest.raises(RuntimeError, match="audit fail"):
        DiagnosisService.submit_expert_review("diag-1", req, exp, db_fail, auto_commit=True)
    db_fail.commit.assert_not_called()


def test_nutrient_expert_review_authorization(monkeypatch):
    from unittest.mock import MagicMock
    from backend.app.models.nutrient_intelligence import NutrientAssessment
    from backend.app.schemas.nutrient_intelligence import NutrientExpertReviewRequest
    from backend.app.services.nutrient_service import NutrientService

    req = NutrientExpertReviewRequest(
        nutrient_assessment_id="na-1",
        review_status="APPROVED",
        agronomist_notes="Verified.",
    )

    # FARMER rejected
    with pytest.raises(HTTPException) as exc_farmer:
        NutrientService.submit_expert_review(MagicMock(), "farmer-1", req, actor_roles=["FARMER"])
    assert exc_farmer.value.status_code == 403

    # Missing/unapproved expert rejected
    for bad_status in ("APPLICATION_SUBMITTED", "REJECTED", "SUSPENDED", "REVOKED"):
        db_bad = MagicMock()
        db_bad.scalars.return_value.first.return_value = ExpertProfile(
            id="p1", user_id="exp-1", highest_degree="M.Sc.", institution="PJTSAU", verification_status=bad_status
        )
        with pytest.raises(HTTPException) as exc_bad:
            NutrientService.submit_expert_review(db_bad, "exp-1", req, actor_roles=["AGRICULTURAL_EXPERT"])
        assert exc_bad.value.status_code == 403

    # Approved expert succeeds
    db_ok = MagicMock()
    db_ok.scalars.return_value.first.return_value = ExpertProfile(
        id="p1", user_id="exp-1", highest_degree="M.Sc.", institution="PJTSAU", verification_status="APPROVED"
    )
    db_ok.get.return_value = NutrientAssessment(id="na-1", soil_test_result_id="st-1", crop_id="cotton", recommended_n_kg_ha=100, recommended_p2o5_kg_ha=50, recommended_k2o_kg_ha=40)
    review = NutrientService.submit_expert_review(db_ok, "exp-1", req, actor_roles=["AGRICULTURAL_EXPERT"])
    assert review.expert_user_id == "exp-1"
    db_ok.commit.assert_called_once()

    # Verify router enforces require_roles
    nutrient_src = Path("backend/app/api/v1/endpoints/nutrient.py").read_text(encoding="utf-8")
    assert "require_roles(SystemRole.AGRICULTURAL_EXPERT.value, SystemRole.ADMIN.value)" in nutrient_src


def test_claim_case_sets_updated_at_in_conditional_update():
    src = Path("backend/app/services/expertconnect/expert_service.py").read_text(encoding="utf-8")
    assert "updated_at=now_utc" in src
    route_src = Path("backend/app/api/v1/endpoints/expertconnect.py").read_text(encoding="utf-8")
    assert "auto_commit=True" in route_src


def test_review_signal_source_version_rollback_and_session_isolation(tmp_path):
    """
    [SQLITE_UNIT] Proves RegionalPulseService.review_signal():
    1. Increments source_version consistently (1 -> 2) and flushes to transaction.
    2. Outer rollback restores UNVALIDATED_OBSERVATION and source_version=1.
    3. A separate Session/connection sees only committed state (never uncommitted review changes).
    4. A flush exception does not leave the session in a falsely committed state.
    """
    from unittest.mock import patch
    from sqlalchemy.orm import sessionmaker
    engine = create_engine(f"sqlite:///{tmp_path / 'review_iso.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with SessionLocal() as setup_db:
        _create_user(setup_db, "res-iso", "res-iso@acrevia.test", "RESEARCHER")
        _create_user(setup_db, "exp-iso", "exp-iso@acrevia.test", "AGRICULTURAL_EXPERT")
        setup_db.add(ExpertProfile(id="prof-iso", user_id="exp-iso", highest_degree="Ph.D.", institution="PJTSAU", verification_status="APPROVED"))
        setup_db.add(ExpertDistrictAssignment(id="assign-iso", expert_profile_id="prof-iso", user_id="exp-iso", district="Warangal", is_active=True))
        setup_db.add(
            RegionalSignal(
                id="sig-iso", district="Warangal", crop_id="cotton",
                signal_category="OBSERVATION_SURGE", signal_title="T", signal_summary="S",
                confidence_tier="EXPERT_REVIEWED", source_observation_count=3, distinct_farms_count=3,
                is_outbreak_claim_suppressed=False, validation_status="UNVALIDATED_OBSERVATION",
                recommended_action="A", observed_start_date=date(2026, 11, 1), observed_end_date=date(2026, 11, 10),
                created_by_user_id="res-iso", source_version=1,
            )
        )
        setup_db.commit()

    # 1. Uncommitted review + rollback restores DB state; separate session never sees uncommitted status
    with SessionLocal() as s1:
        reviewed = RegionalPulseService.review_signal(s1, "sig-iso", "exp-iso", ["AGRICULTURAL_EXPERT"], "APPROVE", "Notes")
        assert reviewed.validation_status == "EXPERT_CONFIRMED"
        assert reviewed.source_version == 2
        with SessionLocal() as reader:
            persisted = reader.get(RegionalSignal, "sig-iso")
            assert persisted.validation_status == "UNVALIDATED_OBSERVATION"
            assert persisted.source_version == 1
        s1.rollback()

    with SessionLocal() as reader:
        persisted = reader.get(RegionalSignal, "sig-iso")
        assert persisted.validation_status == "UNVALIDATED_OBSERVATION"
        assert persisted.source_version == 1

    # 2. Flush exception leaves DB unchanged after rollback
    with SessionLocal() as s2:
        with patch.object(s2, "flush", side_effect=RuntimeError("flush boom")):
            with pytest.raises(RuntimeError, match="flush boom"):
                RegionalPulseService.review_signal(s2, "sig-iso", "exp-iso", ["AGRICULTURAL_EXPERT"], "APPROVE")
        s2.rollback()

    with SessionLocal() as reader:
        persisted = reader.get(RegionalSignal, "sig-iso")
        assert persisted.validation_status == "UNVALIDATED_OBSERVATION"
        assert persisted.source_version == 1

    # 3. Committed review is visible to a new session
    with SessionLocal() as s3:
        RegionalPulseService.review_signal(s3, "sig-iso", "exp-iso", ["AGRICULTURAL_EXPERT"], "APPROVE", "Committed")
        s3.commit()

    with SessionLocal() as reader:
        persisted = reader.get(RegionalSignal, "sig-iso")
        assert persisted.validation_status == "EXPERT_CONFIRMED"
        assert persisted.source_version == 2


def test_auth_service_register_user_enforces_farmer_only_and_handles_empty_role(tmp_path):
    """
    [SQLITE_UNIT] Proves AuthService.register_user():
    - Rejects privileged roles (ADMIN, AGRICULTURAL_EXPERT) with AuthorizationException.
    - Assigns 'FARMER' even when req.role is None or empty string ''.
    - Rejects duplicate phone/email with ConflictException.
    """
    from types import SimpleNamespace
    from sqlalchemy.orm import sessionmaker
    from backend.app.services.auth_service import AuthService
    from backend.app.schemas.auth import UserRegisterRequest
    from backend.app.core.exceptions import AuthorizationException, ConflictException

    engine = create_engine(f"sqlite:///{tmp_path / 'auth_reg.db'}", connect_args={"check_same_thread": False})
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autocommit=False, autoflush=False)

    with SessionLocal() as db:
        for bad_role in ("AGRICULTURAL_EXPERT", "RESEARCHER"):
            req_bad = UserRegisterRequest(
                phone="+919900001111", full_name="Bad Role", password="Password123!", role=bad_role
            )
            with pytest.raises(AuthorizationException):
                AuthService.register_user(db, req_bad)

        # Direct service-layer call with ADMIN or empty role
        with pytest.raises(AuthorizationException):
            AuthService.register_user(
                db,
                SimpleNamespace(
                    phone="+919900001111", email=None, full_name="Admin Try",
                    password="Password123!", language_preference="te", role="ADMIN"
                ),
            )

        res_empty = AuthService.register_user(
            db,
            SimpleNamespace(
                phone="+919900001112", email="farmer1@acrevia.example.com", full_name="Farmer One",
                password="Password123!", language_preference="te", role=""
            ),
        )
        assert res_empty.roles == ["FARMER"]

        req_dup = UserRegisterRequest(
            phone="+919900001112", email="farmer1@acrevia.example.com", full_name="Farmer One",
            password="Password123!", role="FARMER"
        )
        with pytest.raises(ConflictException):
            AuthService.register_user(db, req_dup)

        # Atomic rollback on commit failure
        from unittest.mock import patch
        with patch.object(db, "commit", side_effect=RuntimeError("db commit failed")):
            with pytest.raises(RuntimeError, match="db commit failed"):
                AuthService.register_farmer_account(
                    db,
                    UserRegisterRequest(
                        phone="+919900001199", email="rollback@acrevia.example.com",
                        full_name="Rollback Farmer", password="Password123!", role="FARMER"
                    ),
                )
        assert db.query(User).filter(User.phone == "+919900001199").first() is None


def test_get_db_executes_reset_role_and_clears_context_on_teardown():
    """
    Verifies session.get_db() runs clear_tenant_context() and reset_database_role()
    (RESET ROLE on PostgreSQL) on both normal completion and exception rollback.
    """
    from types import SimpleNamespace
    from unittest.mock import MagicMock, patch
    from backend.app.database import session as session_mod

    fake_db = MagicMock()
    fake_db.info = {"tenant_context": {"tenant_id": "f1", "user_id": "u1", "is_admin": False}}
    fake_db.get_bind.return_value = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    fake_db.in_transaction.return_value = False

    with patch.object(session_mod, "SessionLocal", return_value=fake_db):
        gen = session_mod.get_db()
        yielded = next(gen)
        assert yielded is fake_db
        with pytest.raises(StopIteration):
            next(gen)

    executed_sql = [str(c.args[0]) for c in fake_db.execute.call_args_list]
    assert "RESET ROLE" in executed_sql
    fake_db.commit.assert_called_once()  # persists RESET ROLE without committing app data
    fake_db.rollback.assert_not_called()
    fake_db.close.assert_called_once()

    # Exception path rolls back app tx, commits isolated RESET ROLE, and closes
    fake_db_err = MagicMock()
    fake_db_err.info = {}
    fake_db_err.get_bind.return_value = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    fake_db_err.in_transaction.return_value = False

    with patch.object(session_mod, "SessionLocal", return_value=fake_db_err):
        gen2 = session_mod.get_db()
        next(gen2)
        with pytest.raises(RuntimeError, match="handler error"):
            gen2.throw(RuntimeError("handler error"))

    fake_db_err.rollback.assert_called_once()
    fake_db_err.commit.assert_called_once()
    assert "RESET ROLE" in [str(c.args[0]) for c in fake_db_err.execute.call_args_list]
    fake_db_err.close.assert_called_once()

    # RESET ROLE failure invalidates physical connection and preserves original exception
    fake_db_broken = MagicMock()
    fake_db_broken.info = {}
    fake_db_broken.get_bind.return_value = SimpleNamespace(dialect=SimpleNamespace(name="postgresql"))
    fake_db_broken.in_transaction.return_value = False
    fake_db_broken.execute.side_effect = RuntimeError("reset role failed")

    with patch.object(session_mod, "SessionLocal", return_value=fake_db_broken):
        gen3 = session_mod.get_db()
        next(gen3)
        with pytest.raises(RuntimeError, match="app error"):
            gen3.throw(RuntimeError("app error"))

    fake_db_broken.invalidate.assert_called_once()
    fake_db_broken.close.assert_called_once()


def test_stage_b_role_provisioning_and_hardening_sql_generators():
    """Offline SQL assertions for Stage B roles, verifier, audit trigger, registrar, and dispatcher."""
    from backend.app.database.rls import generate_stage_b_role_provisioning_sql, generate_stage_b_hardening_statements

    role_sql = "\n".join(generate_stage_b_role_provisioning_sql())
    for login_role in ("acrevia_staging_app", "acrevia_worker_login"):
        assert f"CREATE ROLE {login_role} LOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;" in role_sql
    for nologin_role in (
        "acrevia_worker",
        "acrevia_verifier",
        "acrevia_advisory_writer",
        "acrevia_auth_registrar",
        "acrevia_outbox_dispatcher",
    ):
        assert f"CREATE ROLE {nologin_role} NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT;" in role_sql
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC;" in role_sql

    hardening_sql = "\n".join(generate_stage_b_hardening_statements())
    assert "ALTER FUNCTION public.verify_regional_signal_provenance(VARCHAR(36)) SET search_path = pg_catalog, public, pg_temp;" in hardening_sql
    assert "REVOKE ALL ON FUNCTION public.verify_regional_signal_provenance(VARCHAR(36)) FROM PUBLIC, acrevia_worker;" in hardening_sql
    assert "GRANT EXECUTE ON FUNCTION public.verify_regional_signal_provenance(VARCHAR(36)) TO acrevia_outbox_dispatcher;" in hardening_sql
    assert "ALTER FUNCTION public.prevent_audit_log_mutation() SET search_path = pg_catalog, pg_temp;" in hardening_sql
    assert "CREATE OR REPLACE FUNCTION public.register_farmer_account(" in hardening_sql
    assert "OWNER TO acrevia_auth_registrar" in hardening_sql
    assert "CREATE OR REPLACE FUNCTION public.dispatch_provenance_outbox(" in hardening_sql
    assert "FOR UPDATE SKIP LOCKED" in hardening_sql
    assert "OWNER TO acrevia_outbox_dispatcher" in hardening_sql
    assert "GRANT EXECUTE ON FUNCTION public.dispatch_provenance_outbox(INTEGER) TO acrevia_worker_login;" in hardening_sql


def test_stage_b_migration_c329b411c87f_role_prereq_and_downgrade():
    """Verifies Stage B migration c329b411c87f fails fast on missing PostgreSQL roles and defines downgrade."""
    import importlib
    from types import SimpleNamespace
    from unittest.mock import MagicMock

    mig = importlib.import_module(
        "backend.app.database.migrations.versions.c329b411c87f_stage_b_auth_registrar_verifier_and_outbox_dispatcher"
    )
    assert mig.revision == "c329b411c87f"
    assert mig.down_revision == "b219a411c87e"

    bind = MagicMock()
    bind.dialect = SimpleNamespace(name="postgresql")
    bind.execute.return_value.fetchall.return_value = [("acrevia_staging_app",)]
    with pytest.raises(RuntimeError, match="GATE-02 prerequisite failed"):
        mig.verify_stage_b_roles_exist(bind)

    src = Path(mig.__file__).read_text(encoding="utf-8")
    assert "DROP FUNCTION IF EXISTS public.dispatch_provenance_outbox" in src
    assert "DROP FUNCTION IF EXISTS public.register_farmer_account" in src
