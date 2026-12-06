# ACREVIA — PHASE 07 OWNER DECISION PACKET

**Document Path:** `docs/pilot/security/PHASE_07_OWNER_DECISION_PACKET.md`  
**Phase:** 07 — PostgreSQL RLS, Tenant Isolation, Regional Aggregation Privacy & Application Security  
**Baseline Commit:** `afc028ac6417483443a686c5c26214f4f355b257`  
**Authorization Register:** [`PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md`](file:///C:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md)  
**Master Closure Report:** [`PHASE_07_MASTER_EXECUTION_READINESS_AND_CLOSURE_REPORT.md`](file:///C:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_MASTER_EXECUTION_READINESS_AND_CLOSURE_REPORT.md)  
**Whole-Project / Phase 07 Scores:** `60.2%` (Provisional, 14-domain audited) / `34%` (Phase 07 12-category) | `CURRENT WORKING TREE CI: NOT RUN`  
**Status:** **PENDING OWNER REVIEW & EXPLICIT SIGN-OFF** (No approvals recorded herein)

---

## Decision A — `DB-AUTH-01` / `TENANT-MEMBERSHIP-01` (Database Authentication & Tenant Trust Boundary)

### Context
Currently, [`session.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/database/session.py) uses a shared `SessionLocal` pool (`acrevia_staging_app`) for both FastAPI requests (`get_db()`) and background workers ([`run_riskcast_batch.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/tasks/run_riskcast_batch.py)). `get_db()` calls `clear_tenant_context(db)` on exit, but does **not** issue `RESET ROLE`, and PostgreSQL RLS relies on session-scoped GUCs (`app.current_user_id`, `app.current_user_role`, etc.) set by the application tier.

### Options Compared
- **Option A (Recommended for Pilot/Staging): Shared Application Pool + Explicit Trust-Boundary Acceptance + `RESET ROLE` Hardening**
  - **Security Guarantees:** Enforces least-privilege role (`NOBYPASSRLS`, `NOSUPERUSER`), session GUC cleanup via `clear_tenant_context(db)`, and `RESET ROLE` on connection return; background workers remain gated by `DispatchVerifier.verify_target_authorization(...)`.
  - **Residual Risks:** PostgreSQL cannot cryptographically verify JWT claims or farm membership independently of the FastAPI/worker process; an RCE or SQL injection inside the application tier using `acrevia_staging_app` can set arbitrary tenant GUCs.
  - **Operational Complexity:** Low; preserves SQLAlchemy `QueuePool` (`pool_size`, `max_overflow`, `pool_pre_ping`) session-level pooling.
  - **Proposed `RESET ROLE` Patch & Ordering:** In `session.py:get_db()` (`finally:`) and `run_riskcast_batch.py` (`finally:`), execute `RESET ROLE` (guarded for PostgreSQL dialect, after `db.rollback()` on exception and alongside `clear_tenant_context(db)` before `db.close()`), because `SET ROLE` in PostgreSQL is session-scoped and survives `ROLLBACK` if executed prior to or outside a failed transaction, or if a previous request altered the session role. Note: `RESET ROLE` alone does not solve tenant identity.
  - **Migration / Code Impact:** Add PostgreSQL-guarded `RESET ROLE` in `session.py` and `run_riskcast_batch.py`; formally record risk acceptance in the Owner Register.
- **Option B: Per-Session / Per-Principal PostgreSQL Identity**
  - **Security Guarantees:** Eliminates application-tier GUC spoofing by authenticating each session/user directly to PostgreSQL (e.g., JWT-validated DB roles or `SET LOCAL ROLE` per mapped principal).
  - **Residual Risks:** Connection-pool exhaustion, PgBouncer transaction-pooling incompatibilities, and complex role lifecycle management for thousands of farmer accounts.
  - **Operational Complexity:** High; requires connection-pool redesign and dynamic role/JWT proxy infrastructure.

### Required Tests & Exact Approval Required
- **Required Tests:** Connection-pool reuse leakage test (`SET ROLE` + GUC persistence across pooled `SessionLocal` checkouts), `MODE B` PostgreSQL RLS isolation tests (`test_postgresql_rls.py`).
- **Exact Approval Required:** Owner sign-off selecting **Option A** (accepting the application-to-database trust boundary for Phase 07 pilot/staging with `RESET ROLE` hardening) or **Option B** (commissioning per-session DB identity architecture).

---

## Decision B — `RLS-ROLE-ASSIGNMENT-01` (Public Farmer Registration Writer)

### Context
Public self-registration is locked to `FARMER`-only in [`auth_service.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/services/auth_service.py) and [`route.ts`](file:///C:/Users/gokul/OneDrive/Documents/projects/frontend/app/api/v1/auth/register/route.ts), but PostgreSQL lacks the dedicated least-privilege registration writer (`acrevia_auth_registrar` + `register_farmer_account(...)`).

### Options Compared
- **Recommended Option: Dedicated `acrevia_auth_registrar` (`NOBYPASSRLS`) + `register_farmer_account(...)` `SECURITY DEFINER` Writer**
  - **Security Guarantees:** `register_farmer_account(...)` generates UUIDs internally via `gen_random_uuid()`, hardcodes `'FARMER'` role assignment, sets `SET search_path = pg_catalog, public`, omits `ON CONFLICT DO NOTHING` on `user_roles` so unexpected role conflicts fail loudly, and grants `EXECUTE` only to `acrevia_staging_app` (revoked from `PUBLIC`). Explicit role-scoped RLS policies are required on **both** `public.users` and `public.user_roles` because `FORCE ROW LEVEL SECURITY` applies to `NOBYPASSRLS` function owners.
  - **Alternatives:** Granting `INSERT` on `users` and `user_roles` directly to `acrevia_staging_app` (rejected: weakens protection against self-promotion to `ADMIN`/`AGRICULTURAL_EXPERT` via SQL).
  - **Implementation Scope:** New Alembic migration + `rls.py` policy/crosswalk updates + staging role provisioning.
  - **Risks:** Misconfigured `FORCE RLS` policy on `user_roles` will break farmer registration in staging until `MODE B` tests verify it.

### Required Tests & Exact Approval Required
- **Required Tests:** `MODE B` PostgreSQL tests verifying farmer registration succeeds, `EXPERT`/`ADMIN` self-assignment fails closed, duplicate phone/email fails cleanly, and `acrevia_staging_app` cannot directly `INSERT` into `user_roles`.
- **Exact Approval Required:** Owner approval under `GATE-02` / `GATE-03` to provision `acrevia_auth_registrar` and apply the registrar DDL migration.

---

## Decision C — `VERIFIER-SEC-01` (Provenance Verifier & Outbox Dispatcher Separation)

### Context
[`rls.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/database/rls.py) and migration `b219a411c87e` define `acrevia_verifier` and `verify_regional_signal_provenance(VARCHAR(36))`, but `acrevia_outbox_dispatcher` and `dispatch_provenance_outbox(p_batch_limit)` are not yet provisioned, and `process_provenance_outbox()` currently has no production scheduler/worker entrypoint.

### Options Compared
- **Recommended Option: Two-Role Separation (`acrevia_verifier` Read-Only + `acrevia_outbox_dispatcher` Bounded Worker)**
  - **Security Guarantees:** `acrevia_verifier` has read-only access to provenance sources and owns `verify_regional_signal_provenance(VARCHAR(36))`; `EXECUTE` is granted **only** to `acrevia_outbox_dispatcher` (revoked from `PUBLIC` and `acrevia_staging_app`). `dispatch_provenance_outbox(p_batch_limit)` enforces `1 <= p_batch_limit <= 50`, uses `FOR UPDATE SKIP LOCKED` on `provenance_outbox_events`, and returns only a batch summary.
  - **Alternatives:** Allowing `acrevia_staging_app` to call `verify_regional_signal_provenance` directly (rejected: exposes arbitrary signal-ID probing and weakens separation of duties).
  - **Implementation Scope:** Provision `acrevia_outbox_dispatcher`, add `dispatch_provenance_outbox(p_batch_limit)` migration, and deploy bounded scheduler/worker.
  - **Risks:** Without an active scheduler/worker, `provenance_outbox_events` rows remain `PENDING` indefinitely in production.

### Required Tests & Exact Approval Required
- **Required Tests:** `MODE B` concurrency tests (`FOR UPDATE SKIP LOCKED`), `p_batch_limit` bounds (`0`, `51` rejected), `acrevia_staging_app` `EXECUTE` denial on `verify_regional_signal_provenance`, and outbox dead-letter recovery.
- **Exact Approval Required:** Owner approval under `GATE-02` / `GATE-03` to provision `acrevia_outbox_dispatcher` and deploy the bounded outbox worker.

---

## Decision D — `DB-CREDENTIAL-EXPOSURE-01` (Historical Credential Incident Remediation)

### Context
[`frontend/lib/server/db.ts`](file:///C:/Users/gokul/OneDrive/Documents/projects/frontend/lib/server/db.ts) is clean at `afc028a` (requires `process.env.DATABASE_URL`), but ancestor commit `63deadd` still contains historical Neon credentials in Git history.

### Owner-Operated Plan
- **Recommended Option:** Immediate Neon credential rotation + deployment environment replacement + Git history scrub (`git filter-repo` / BFG) + collaborator re-clone + post-scrub secret scan.
- **Alternatives:** Credential rotation only with documented risk acceptance if repository is strictly private (leaves historical string in Git objects, though invalidated).
- **Risks:** Rotating credentials without coordinated env var replacement causes staging/production downtime; rewriting Git history without collaborator coordination risks re-pushing old commits.
- **Exact Approval Required:** Owner execution of credential rotation and explicit `GATE-04` authorization for Git history rewrite.

---

## Decision E — `GATE-02` through `GATE-05` (Staging, Migration, Live Verification & Release Gates)

| Gate | Scope | Prerequisites | Required Closure Evidence | Current Status |
|---|---|---|---|---|
| `GATE-02` | Live PG Role Provisioning & Alembic Migrations (`staging-rls-phase07`) | `GATE-01` approved; Owner DB admin credentials | Role inventory (`NOBYPASSRLS`), `alembic current` == head | `[ ] UNCHECKED` |
| `GATE-03` | Stage B DDL (`Registrar`, `Dispatcher`/`Verifier`) + `MODE B` Live PG Verification | `GATE-02` + Decisions A, B, C approved | All `test_postgresql_rls.py` live-PG tests passing | `[ ] UNCHECKED` |
| `GATE-04` | Stage C Credential Rotation & `63deadd` Git History Scrub | Owner Neon console + deployment env access | Rotation timestamp, env health check, clean secret scan | `[ ] UNCHECKED` |
| `GATE-05` | Git Commit/Push + Tier C Rollout | Linux CI green + `GATE-02..04` closed | Green CI run URL, signed release checklist | `[ ] UNCHECKED` |
