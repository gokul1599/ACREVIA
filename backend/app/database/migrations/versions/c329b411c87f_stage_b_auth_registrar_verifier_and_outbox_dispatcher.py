"""stage_b_auth_registrar_verifier_and_outbox_dispatcher

Revision ID: c329b411c87f
Revises: b219a411c87e
Create Date: 2026-12-06 19:35:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from backend.app.database.rls import generate_stage_b_hardening_statements

# revision identifiers, used by Alembic.
revision: str = "c329b411c87f"
down_revision: Union[str, None] = "b219a411c87e"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

REQUIRED_STAGE_B_ROLES = (
    "acrevia_staging_app",
    "acrevia_worker_login",
    "acrevia_worker",
    "acrevia_verifier",
    "acrevia_auth_registrar",
    "acrevia_outbox_dispatcher",
)


def verify_stage_b_roles_exist(bind) -> None:
    """Fail fast before applying Stage B DDL if GATE-02 roles are not provisioned."""
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return
    rows = bind.execute(
        sa.text("SELECT rolname FROM pg_roles WHERE rolname = ANY(:roles)"),
        {"roles": list(REQUIRED_STAGE_B_ROLES)},
    ).fetchall()
    present = {row[0] for row in rows}
    missing = [role for role in REQUIRED_STAGE_B_ROLES if role not in present]
    if missing:
        raise RuntimeError(
            "GATE-02 prerequisite failed: missing PostgreSQL roles for Stage B migration "
            f"c329b411c87f: {', '.join(missing)}. Provision roles before running alembic upgrade."
        )


def upgrade() -> None:
    bind = op.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return
    verify_stage_b_roles_exist(bind)
    for stmt in generate_stage_b_hardening_statements():
        op.execute(stmt)


def downgrade() -> None:
    bind = op.get_bind()
    if getattr(getattr(bind, "dialect", None), "name", None) != "postgresql":
        return
    op.execute("REVOKE EXECUTE ON FUNCTION public.dispatch_provenance_outbox(INTEGER) FROM acrevia_worker_login;")
    op.execute("DROP FUNCTION IF EXISTS public.dispatch_provenance_outbox(INTEGER);")
    op.execute("REVOKE SELECT, UPDATE ON TABLE public.provenance_outbox_events FROM acrevia_outbox_dispatcher;")
    op.execute("REVOKE EXECUTE ON FUNCTION public.register_farmer_account(VARCHAR(30), VARCHAR(255), VARCHAR(255), VARCHAR(150), VARCHAR(10)) FROM acrevia_staging_app;")
    op.execute("DROP FUNCTION IF EXISTS public.register_farmer_account(VARCHAR(30), VARCHAR(255), VARCHAR(255), VARCHAR(150), VARCHAR(10));")
    op.execute("DROP POLICY IF EXISTS user_roles_registrar_insert_policy ON public.user_roles;")
    op.execute("DROP POLICY IF EXISTS users_registrar_insert_policy ON public.users;")
    op.execute("REVOKE INSERT ON TABLE public.users, public.user_roles FROM acrevia_auth_registrar;")
    op.execute("REVOKE SELECT ON TABLE public.roles FROM acrevia_auth_registrar;")
    op.execute("ALTER FUNCTION public.prevent_audit_log_mutation() RESET search_path;")
    op.execute("REVOKE EXECUTE ON FUNCTION public.verify_regional_signal_provenance(VARCHAR(36)) FROM acrevia_outbox_dispatcher;")
    op.execute("GRANT EXECUTE ON FUNCTION public.verify_regional_signal_provenance(VARCHAR(36)) TO acrevia_worker;")
    op.execute("ALTER FUNCTION public.verify_regional_signal_provenance(VARCHAR(36)) SET search_path = public, pg_temp;")
