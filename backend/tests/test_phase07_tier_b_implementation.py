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
    user = User(id=user_id, email=email, full_name=email, password_hash="x", is_active=True)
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
    assert len(fn_stmts) == 2
    for fn in fn_stmts:
        assert fn.count("$$") == 2
        assert ";" in fn.split("$$")[1]  # internal semicolons preserved intact

    trg_stmts = [s for s in stmts if "CREATE TRIGGER" in s]
    assert len(trg_stmts) == 1
    assert "trg_regional_signal_evidences_append_only" in trg_stmts[0]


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
