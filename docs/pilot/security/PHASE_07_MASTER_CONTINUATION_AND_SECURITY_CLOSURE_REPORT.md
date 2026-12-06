# ACREVIA — PHASE 07 MASTER CONTINUATION AND SECURITY CLOSURE REPORT

**Document Path:** `docs/pilot/security/PHASE_07_MASTER_CONTINUATION_AND_SECURITY_CLOSURE_REPORT.md`  
**Phase:** 07 — PostgreSQL RLS, Tenant Isolation, Regional Aggregation Privacy & Application Security  
**Execution Mode:** Consolidated Offline Audit, Safe Verification, Architecture Validation & Readiness Preparation  
**Repository:** `C:/Users/gokul/OneDrive/Documents/projects`  
**Baseline Commit:** `afc028ac6417483443a686c5c26214f4f355b257` (`main == origin/main`)  
**Previous Report:** [`PHASE_07_STAGE_A_SQLITE_INTEGRATION_AND_CONTINUATION_REPORT.md`](file:///C:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_STAGE_A_SQLITE_INTEGRATION_AND_CONTINUATION_REPORT.md)

---

## 1. Baseline & Working-Tree Integrity

- **Repository Root:** `C:/Users/gokul/OneDrive/Documents/projects`
- **Branch:** `main`
- **`HEAD` / `origin/main`:** `afc028ac6417483443a686c5c26214f4f355b257` (synchronized)
- **Staged Changes:** None (`git diff --cached --name-only` empty)
- **Whitespace / Conflict Marker Check:** `git diff --check` exited with `0`
- **Tracked Modified Files (17):**
  1. `backend/app/api/v1/endpoints/expertconnect.py`
  2. `backend/app/api/v1/endpoints/knowledge.py`
  3. `backend/app/api/v1/endpoints/nutrient.py`
  4. `backend/app/core/config.py`
  5. `backend/app/database/migrations/versions/b219a411c87e_phase07_advisories_expert_review_outbox_and_grants.py`
  6. `backend/app/database/rls.py`
  7. `backend/app/security/dependencies.py`
  8. `backend/app/services/auth_service.py`
  9. `backend/app/services/commons_service.py`
  10. `backend/app/services/connect_service.py`
  11. `backend/app/services/diagnosis_service.py`
  12. `backend/app/services/expertconnect/expert_service.py`
  13. `backend/app/services/nutrient_service.py`
  14. `backend/app/services/regional_pulse_service.py`
  15. `backend/tests/test_phase07_tier_b_implementation.py`
  16. `backend/tests/test_rls_offline_ddl.py`
  17. `frontend/app/api/v1/auth/register/route.ts`
- **Untracked Items (7, all preserved untouched except newly authored report):**
  - `.neon` (not accessed or read)
  - `Yugaantar-Track2/` (untouched)
  - `browser_qa_raw.json` (untouched)
  - `exports_tmp/` (untouched)
  - `mission_upgrade_browser_check.json` (untouched)
  - `package.json` (untouched)
  - `docs/pilot/security/PHASE_07_STAGE_A_SQLITE_INTEGRATION_AND_CONTINUATION_REPORT.md` (prior Stage A report)

No source code, migrations, tests, CI workflows, `.neon`, `.env`, or Git history were modified during this pass.

---

## 2. Stage A — SQLite Integration & CI Runner Verification

### 2.1 Local Windows SQLite Blocker
- **Command:** `C:\Users\gokul\AppData\Roaming\uv\python\cpython-3.11-windows-x86_64-none\python.exe -c "import sqlite3; print(sqlite3.sqlite_version)"`
- **Outcome:** Blocked by Windows Application Control:
  `ImportError: DLL load failed while importing _sqlite3: An Application Control policy has blocked this file.`
- **Impact:** [`conftest.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/tests/conftest.py) binds `TEST_DATABASE_URL = "sqlite:///:memory:"` and `test_engine` at import time, preventing local Windows execution of SQLite-backed FastAPI/ORM integration tests without bypassing host policy (strictly prohibited).

### 2.2 Linux CI Runner Verification
- **Workflow Inspected:** [`.github/workflows/ci.yml`](file:///C:/Users/gokul/OneDrive/Documents/projects/.github/workflows/ci.yml) (lines 1–72)
- **Runner:** `ubuntu-latest`, Python `3.11`, `DATABASE_URL: "sqlite:///:memory:"`, `JWT_SECRET_KEY: "test-secret-key-for-ci-pipeline-0123456789"`, `STORAGE_PROVIDER: "LOCAL"`, `PYTHONPATH: "."`.
- **Command:** `python -m pytest backend/tests tests/ml tests/api -v`
- **Assessment:** Linux CI runners are unaffected by the Windows `_sqlite3.pyd` Application Control block, so SQLite integration tests execute in GitHub Actions. However, `.github/workflows/ci.yml` does not run live PostgreSQL RLS integration tests (`test_postgresql_rls.py` live-PG cases require an explicit PostgreSQL target under Owner-gated `GATE-02` / `MODE B`).

### 2.3 Offline Test Verification Results (Python 3.11.16, `--noconftest`)
- [`test_rls_offline_ddl.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/tests/test_rls_offline_ddl.py): **9 passed**
- [`test_orm_rls_alignment.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/tests/test_orm_rls_alignment.py): **12 passed**
- [`test_rls_policy_semantics.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/tests/test_rls_policy_semantics.py): **14 passed**
  - Combined RLS offline suite: **35 passed** in `3.93s`
- [`test_phase07_tier_b_implementation.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/tests/test_phase07_tier_b_implementation.py) (`-k "not (d01_official_advisories or d03_expert_review or recover_suppressed or farm_update)"`): **18 passed, 4 deselected** in `16.11s`
- [`test_postgresql_rls.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/tests/test_postgresql_rls.py) (`-k "test_complete_table_classification_coverage"`): **1 passed, 27 deselected** in `4.06s`
- **Total Collected in `backend/tests/` (`--noconftest --collect-only -q`):** `385` tests
  - **Passed (this session):** `54` unique node IDs (`0` failed)
  - **Blocked (Windows `_sqlite3.pyd` Application Control):** `15` tests (`4` deselected in `test_phase07_tier_b_implementation.py` + `11` SQLite tests in `test_postgresql_rls.py` [`test_tenant_context_lifecycle_sqlite` + `10` `db_session` tests])
  - **Not Run (this session):** `316` remaining tests (`16` live-PostgreSQL tests in `test_postgresql_rls.py` gated on `MODE B` / `GATE-02`, plus `300` non-Phase-07-targeted tests in other `backend/tests/` modules)

---

## 3. Application Security & Role Matrix Audit

All Tier B application-layer controls verified in local source remain intact:
- **Role & Resource Guards ([`dependencies.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/security/dependencies.py)):** `require_roles()` permits `ADMIN` unconditionally before checking `allowed_roles`; `verify_farm_access()` and `verify_approved_expert()` enforce farm ownership/membership and verified expert status.
- **Public Registration Hardening ([`auth_service.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/services/auth_service.py), [`route.ts`](file:///C:/Users/gokul/OneDrive/Documents/projects/frontend/app/api/v1/auth/register/route.ts)):** Public self-registration is locked to `FARMER`-only; non-farmer role requests fail closed with HTTP `403`.
- **Expert Workflows & Transaction Atomicity ([`diagnosis_service.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/services/diagnosis_service.py), [`expert_service.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/services/expertconnect/expert_service.py), [`nutrient_service.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/services/nutrient_service.py), [`nutrient.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/api/v1/endpoints/nutrient.py)):** Nutrient expert-review authorization gap is closed, diagnosis review and ExpertConnect timestamp/locking transitions maintain transaction atomicity.
- **Regional Pulse Privacy ([`regional_pulse_service.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/services/regional_pulse_service.py)):** Aggregation thresholds, suppression recovery, and field-level PII stripping remain enforced.
- **Fail-Closed Configuration ([`config.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/core/config.py)):** Enforces explicit `ACREVIA_ENV`, `DATABASE_URL`, `JWT_SECRET_KEY`, `DEBUG`, and `RATE_LIMIT_FAIL_MODE` validation.

---

## 4. Stage B — Architecture Validation: `DB-AUTH-01` & `TENANT-MEMBERSHIP-01`

### 4.1 Current Pool Lifecycle ([`session.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/database/session.py))
- `SessionLocal` uses a shared SQLAlchemy connection pool (`pool_size`, `max_overflow`, `pool_pre_ping: True`).
- `get_db()` yields a session, rolls back on exception, and in `finally:` calls `clear_tenant_context(db)` followed by `db.close()`.

### 4.2 Trust-Boundary Gap
- A shared application role (`acrevia_staging_app`) cannot cryptographically verify JWT claims or farm membership inside PostgreSQL alone; PostgreSQL RLS relies on session-scoped GUCs (`app.current_user_id`, `app.current_user_role`, etc.) set by the FastAPI application tier.
- Additionally, `get_db()` currently calls `clear_tenant_context(db)` on pool return, which resets tenant GUCs, but does **not** issue `RESET ROLE`. Any connection that executes `SET ROLE` without an explicit `RESET ROLE` would leak elevated or altered role state across pooled requests.
- **Resolution Path:** Requires Owner decision (see Section 13) either to formally accept the trusted-application-pool trust boundary (with mandatory `RESET ROLE` + `clear_tenant_context(db)` hardening on checkout/return) or to commission per-session/JWT-authenticated PostgreSQL roles.

---

## 5. Stage B — Architecture Validation: `RLS-ROLE-ASSIGNMENT-01`

The Farmer registration database writer (`acrevia_auth_registrar` + `register_farmer_account(...)` `SECURITY DEFINER` function) design is validated against `FORCE ROW LEVEL SECURITY`:
- **`FORCE RLS` Applies to `NOBYPASSRLS` Owners:** Because both `public.users` and `public.user_roles` have `FORCE ROW LEVEL SECURITY` enabled, `acrevia_auth_registrar` (which must be `NOBYPASSRLS`) requires explicit role-scoped RLS policies on **both** `public.users` and `public.user_roles` rather than assuming `SECURITY DEFINER` bypasses RLS.
- **Identity & Conflict Integrity:** `register_farmer_account(...)` must generate UUIDs internally via `gen_random_uuid()` (never trusting caller-supplied IDs) and must **not** use `ON CONFLICT DO NOTHING` on `user_roles`, so unexpected role/identity conflicts fail loudly instead of silently succeeding.
- **Status:** Design validated offline; PostgreSQL role provisioning and migration execution remain gated under `GATE-02` / `GATE-03`.

---

## 6. Stage B — Architecture Validation: `VERIFIER-SEC-01`

The Regional Pulse provenance verification and outbox dispatch architecture uses a strict two-role separation of duties:
- **`acrevia_verifier` (Read-Only Verifier):** Owns/executes `verify_regional_signal_provenance(VARCHAR(36))` with read-only access to provenance evidence sources. `EXECUTE` on `verify_regional_signal_provenance` is granted **exclusively** to `acrevia_outbox_dispatcher` (revoked from `PUBLIC` and `acrevia_staging_app`).
- **`acrevia_outbox_dispatcher` (Bounded Outbox Worker):** Owns `dispatch_provenance_outbox(p_batch_limit)` with strict input validation (`p_batch_limit` bounded to `1..50`), `FOR UPDATE SKIP LOCKED` on `provenance_outbox_events` (`PRIVATE_OPERATIONAL`, `FORCE RLS`), and returns only a minimal batch summary (no raw evidence PII).
- **Status:** Design validated offline; live role creation, `GRANT`/`REVOKE`, and concurrency testing remain gated under `GATE-02` / `GATE-03`.

---

## 7. 135-Table & DDL Coverage Reconciliation

Verified programmatically against [`rls.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/database/rls.py) and SQLAlchemy `Base.metadata.tables` in Python `3.11.16`:
- **Model / Classification / Crosswalk Parity:** `135 == 135 == 135` (`DIFFS: [] []`)
- **Generated DDL Counts:**
  - `ENABLE ROW LEVEL SECURITY`: `135`
  - `FORCE ROW LEVEL SECURITY`: `112`
  - `DROP POLICY`: `270`
  - `CREATE POLICY`: `266`
  - `GRANT`: `137`
  - `REVOKE`: `182`
  - Hardening statements: `25`
  - Security functions: `3`
  - Append-only triggers: `2` (`audit_logs` and `regional_signal_evidences`)
- **Public Table Hardening:** `official_advisories` (`PUBLIC`, `FORCE RLS`) restricts `SELECT` to 15 non-sensitive columns and sets `DELETE=False`.

---

## 8. Stage C — Credential Incident Readiness (`DB-CREDENTIAL-EXPOSURE-01`)

- **Current Working Tree:** `frontend/lib/server/db.ts` is clean at `afc028ac6417483443a686c5c26214f4f355b257` (hardcoded credentials removed).
- **Historical Exposure:** Ancestor commit `63deadd` still contains the exposed database URI in Git history.
- **Owner Execution Checklist (All `OPEN` — strictly prohibited in offline mode):**
  1. Rotate the exposed Neon/PostgreSQL database password/credentials immediately in the Neon console.
  2. Invalidate active sessions / old connection strings and update deployment environment variables (Vercel / staging / production).
  3. Verify `frontend/lib/server/db.ts` and all runtime environments fail closed without fallback credentials.
  4. Execute coordinated Git history rewrite (`git filter-repo` / BFG) + force-push + collaborator re-clone, or formally document risk acceptance if repository is private and credentials are rotated.

---

## 9. Owner Authorization & Gate Readiness

From [`PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md`](file:///C:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md):
- **`GATE-01`:** `[x] APPROVED` (`2026-11-10`, target `staging-rls-phase07`, token `AUTH-TOKEN-GOKULK-20261110-GATE01-APPROVED`)
- **`GATE-02` (Live PostgreSQL Role Provisioning & Migration Execution):** `[ ] UNCHECKED`
- **`GATE-03` (Stage B Implementation — Registrar & Dispatcher/Verifier DDL + `MODE B` Live PG Verification):** `[ ] UNCHECKED`
- **`GATE-04` (Stage C Credential Rotation & Git History Remediation):** `[ ] UNCHECKED`
- **`GATE-05` (Production / Tier C Deployment & Commit/Push Authorization):** `[ ] UNCHECKED`

---

## 10. Completion Percentage Recalculation

| Workstream | Status | Weight | Earned | Evidence Basis |
|---|---|---:|---:|---|
| Application Tier B Remediation & Role Audit | `COMPLETE_OFFLINE_ONLY` | 25% | 25% | Source verified + 18 offline Tier B tests passed |
| RLS 135-Table DDL & Crosswalk Parity | `OFFLINE_VERIFIED` | 20% | 20% | `135 == 135 == 135`; 35 RLS offline tests passed |
| Stage A SQLite & CI Reconciliation | `BLOCKED_LOCALLY` / `CI_READY` | 10% | 5% | `.github/workflows/ci.yml` verified; 15 local SQLite tests blocked by Windows App Control |
| Stage B Architecture (`DB-AUTH-01`, `Registrar`, `Verifier`) | `DESIGN_VALIDATED` / `NOT_PROVISIONED` | 15% | 6% | Designs validated offline; live role DDL/migrations gated (`GATE-02`/`03`) |
| Live PostgreSQL `MODE B` Verification | `UNVERIFIED` | 15% | 0% | 16 live-PG tests unexecuted (`GATE-02` required) |
| Stage C Credential Rotation & History Scrub | `OPEN` | 10% | 2% | `HEAD` clean; rotation & `63deadd` history scrub Owner-gated (`GATE-04`) |
| Tier C / Deployment / Git Closure | `NOT_EXECUTED` | 5% | 0% | `GATE-05` unchecked |
| **Total Verified Phase 07 Completion** | **Provisional** | **100%** | **58%** | Reflects validated Stage B designs + CI verification; remaining 42% is Owner/live-PG gated |

---

## 11. Risk Register & Open Defects

| ID | Severity | Area | Status | Summary |
|---|---|---|---|---|
| `DB-CREDENTIAL-EXPOSURE-01` | **CRITICAL** | Secrets / Git History | `OPEN` | Historical URI in commit `63deadd`; requires rotation + env update + history scrub (`GATE-04`). |
| `DB-AUTH-01` / `TENANT-MEMBERSHIP-01` | **HIGH** | DB Pool / RLS Trust | `OPEN` | Shared `acrevia_staging_app` pool cannot cryptographically verify JWT/farm membership; `get_db()` lacks `RESET ROLE`. |
| `RLS-ROLE-ASSIGNMENT-01` | **HIGH** | Registration Writer | `OPEN` | `acrevia_auth_registrar` + `register_farmer_account(...)` designed, not yet provisioned in PostgreSQL (`GATE-02`/`03`). |
| `VERIFIER-SEC-01` | **HIGH** | Provenance / Outbox | `OPEN` | `acrevia_verifier` + `acrevia_outbox_dispatcher` two-role design validated, not yet provisioned (`GATE-02`/`03`). |
| `SQLITE-WIN-APPCTRL-01` | **MEDIUM** | Local Test Env | `BLOCKED` | Windows Application Control blocks `_sqlite3.pyd` (15 local tests); Linux CI unaffected. |

---

## 12. Exact Scope Boundaries & Non-Actions Confirmed

- No edits were made to application source, Alembic migrations, test files, `.github/workflows/ci.yml`, `.neon`, `.env`, or `Yugaantar-Track2/`.
- No credentials were read, printed, copied, or rotated.
- No Git commits, stages, pushes, resets, stashes, or history rewrites were executed.
- No connections were made to Neon, staging, or production PostgreSQL, and no roles, grants, or migrations were executed.
- Windows Application Control was not bypassed.

---

## 13. Owner Decisions Required

1. **`DB-AUTH-01` / `TENANT-MEMBERSHIP-01`:** Approve formal risk acceptance of the trusted-application-pool model (with `RESET ROLE` + `clear_tenant_context` hardening) or authorize per-session PostgreSQL identity architecture.
2. **`GATE-02` & `GATE-03`:** Authorize staging PostgreSQL migration execution, provisioning of `acrevia_auth_registrar`, `acrevia_verifier`, and `acrevia_outbox_dispatcher`, and `MODE B` live-PG RLS verification.
3. **`GATE-04` (`DB-CREDENTIAL-EXPOSURE-01`):** Execute Neon credential rotation, deployment env updates, and authorize Git history rewrite for commit `63deadd`.
4. **`GATE-05`:** Authorize commit/push of the 17 Phase 07 modified files (after CI verification) and subsequent Tier C rollout.

---

## 14. Recommended Next Execution Stage Prompt

> **Recommended Next Stage (`GATE-04` + `GATE-02`/`03` Owner Execution):**  
> *"Owner has completed Neon credential rotation, updated deployment secrets, and checked `GATE-02` and `GATE-03` in `docs/pilot/security/PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md` for `staging-rls-phase07`. Execute Stage B implementation (`acrevia_auth_registrar`, `register_farmer_account`, `acrevia_verifier`, `acrevia_outbox_dispatcher`, `dispatch_provenance_outbox`, and `RESET ROLE` pool cleanup), run Alembic migrations on staging, and execute `MODE B` live PostgreSQL verification for all 16 `test_postgresql_rls.py` live-PG tests."*

---

## 15. Exact Status Block

```text
BASELINE_COMMIT: afc028ac6417483443a686c5c26214f4f355b257
WORKING_TREE_STATE: 17_MODIFIED_TRACKED_FILES_7_UNTRACKED_ITEMS_ZERO_STAGED_CLEAN_DIFF
OWNER_REVIEW_STATUS: APPROVED_FOR_OFFLINE_TIER_B_PENDING_OWNER_GATES_02_TO_05
APPLICATION_REMEDIATION_STATUS: COMPLETE_OFFLINE_ONLY
RLS_DDL_STATUS: OFFLINE_VERIFIED
DB_AUTH_STATUS: OPEN
RLS_ROLE_ASSIGNMENT_STATUS: OPEN
VERIFIER_SEC_STATUS: OPEN
DB_CREDENTIAL_EXPOSURE_STATUS: OPEN
SQLITE_INTEGRATION_STATUS: BLOCKED_LOCALLY_WINDOWS_APPCTRL_CI_LINUX_READY
LIVE_POSTGRESQL_STATUS: UNVERIFIED
TIER_C_STATUS: NOT_EXECUTED
MODE_B_STATUS: NOT_AUTHORIZED
TESTS_PASSED: 54
TESTS_FAILED: 0
TESTS_BLOCKED: 15
TESTS_NOT_RUN: 316
COMPLETION_PERCENTAGE: 58%
NEXT_AUTHORIZED_STAGE: OWNER_GATE_04_CREDENTIAL_ROTATION_AND_GATE_02_03_STAGING_PROVISIONING_MODE_B
```
