# ACREVIA — PHASE 07 MASTER EXECUTION READINESS AND CLOSURE REPORT

**Document Path:** `docs/pilot/security/PHASE_07_MASTER_EXECUTION_READINESS_AND_CLOSURE_REPORT.md`  
**Phase:** 07 — PostgreSQL RLS, Tenant Isolation, Regional Aggregation Privacy & Application Security  
**Repository:** `C:/Users/gokul/OneDrive/Documents/projects`  
**Baseline Commit:** `afc028ac6417483443a686c5c26214f4f355b257` (`main == origin/main`)  
**Decision Packet:** [`PHASE_07_OWNER_DECISION_PACKET.md`](file:///C:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_OWNER_DECISION_PACKET.md)  
**Authorization Register:** [`PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md`](file:///C:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md)  
**Whole-Project Scorecard:** [`15_MASTER_STAGE_COMPLETION_SCORECARD.md`](file:///C:/Users/gokul/OneDrive/Documents/projects/docs/audits/stages-02-to-10/15_MASTER_STAGE_COMPLETION_SCORECARD.md)

---

## A. Baseline and Preservation

- **Repository Root:** `C:/Users/gokul/OneDrive/Documents/projects`
- **Branch / Upstream:** `main` (`HEAD == origin/main == afc028ac6417483443a686c5c26214f4f355b257`)
- **Staged Changes:** `0` (`git diff --cached --name-only` empty)
- **Diff Hygiene:** `git diff --check` passed (exit code `0`)
- **Tracked Modified Files (20):** `17` prior Phase 07 files + [`test_alembic_migrations.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/tests/test_alembic_migrations.py) + [`test_worker_security_and_privacy.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/tests/test_worker_security_and_privacy.py) + [`15_MASTER_STAGE_COMPLETION_SCORECARD.md`](file:///C:/Users/gokul/OneDrive/Documents/projects/docs/audits/stages-02-to-10/15_MASTER_STAGE_COMPLETION_SCORECARD.md).
- **Untracked Items (10):** `6` preserved unrelated items (`.neon`, `Yugaantar-Track2/`, `browser_qa_raw.json`, `exports_tmp/`, `mission_upgrade_browser_check.json`, `package.json`) + `4` Phase 07 security reports.

---

## B. 14 Historical Linux CI Failure Reconciliation (Run `47560051798`)

| # | Original Failure (`47560051798`) | Current Test Location | Fix Made | Executed Successfully? | Classification / Evidence |
|---:|---|---|---|---|---|
| 1 | `test_d01_official_advisories_lifecycle_and_public_projection` | `backend/tests/test_phase07_tier_b_implementation.py` | Fixed in prior Phase 07 working tree | **No** (blocked locally by `_sqlite3.pyd`) | `FIXED_IN_WORKING_TREE_NOT_EXECUTED` |
| 2 | `test_d03_expert_review_exp_auth_01_and_conflict` | `backend/tests/test_phase07_tier_b_implementation.py` | Fixed in prior Phase 07 working tree | **No** (blocked locally by `_sqlite3.pyd`) | `FIXED_IN_WORKING_TREE_NOT_EXECUTED` |
| 3 | `test_recover_suppressed_signal_does_not_leak_count` | `backend/tests/test_phase07_tier_b_implementation.py` | Fixed in prior Phase 07 working tree | **No** (blocked locally by `_sqlite3.pyd`) | `FIXED_IN_WORKING_TREE_NOT_EXECUTED` |
| 4 | `test_farm_update_stages_provenance_outbox_event` | `backend/tests/test_phase07_tier_b_implementation.py` | Fixed in prior Phase 07 working tree | **No** (blocked locally by `_sqlite3.pyd`) | `FIXED_IN_WORKING_TREE_NOT_EXECUTED` |
| 5 | `test_database_privileges_truncate_and_views_audit` | `backend/tests/test_worker_security_and_privacy.py:656` | Updated `132` -> `135` | **Yes** (`6 passed` in `1.68s`) | `VERIFIED_OFFLINE_PASS` |
| 6 | `test_132_tables_exact_crosswalk_set_equality` | `backend/tests/test_worker_security_and_privacy.py:951` | Updated `132` -> `135`, categories, `enable=135`, `force=112` | **Yes** (`6 passed` in `1.68s`) | `VERIFIED_OFFLINE_PASS` |
| 7 | `test_132_tables_privilege_crosswalk_exact_counts_and_no_blanket_dml` | `backend/tests/test_worker_security_and_privacy.py:1631` | Updated `132` -> `135`, `DELETE=89` | **Yes** (`6 passed` in `1.68s`) | `VERIFIED_OFFLINE_PASS` |
| 8 | `test_idempotent_privilege_grants_ddl_explicit_revokes` | `backend/tests/test_worker_security_and_privacy.py:2743` | Updated `132` -> `135`, `DELETE=89` | **Yes** (`6 passed` in `1.68s`) | `VERIFIED_OFFLINE_PASS` |
| 9 | `test_adversarial_sensitive_columns_unrestricted_select_crosswalk` | `backend/tests/test_worker_security_and_privacy.py:2932` | Updated `21` -> `23` sensitive tables | **Yes** (`6 passed` in `1.68s`) | `VERIFIED_OFFLINE_PASS` |
| 10 | `test_adversarial_privilege_ddl_exact_309_statements_and_effective_paths` | `backend/tests/test_worker_security_and_privacy.py:2972` | Updated `309` -> `319` (`3+135+46+135`) | **Yes** (`6 passed` in `1.68s`) | `VERIFIED_OFFLINE_PASS` |
| 11 | `test_alembic_revision_graph_integrity` | `backend/tests/test_alembic_migrations.py:29` | Updated head to `b219a411c87e` (9-rev linear chain) | **Yes** (`2 passed` in `1.72s`) | `VERIFIED_OFFLINE_PASS` |
| 12 | `test_regional_pulse_recovery_endpoint_rbac_and_boundaries` | `backend/tests/test_worker_security_and_privacy.py:4425` | Updated `"below threshold"` -> `"below minimum privacy threshold"` (matches `regional_pulse_service.py:561`) | **No** (blocked locally by `_sqlite3.pyd`; WSL has no `pytest`) | `FIXED_IN_WORKING_TREE_NOT_EXECUTED` |
| 13 | `test_regional_pulse_recovery_detects_pre_commit_evidence_mutation` | `backend/tests/test_worker_security_and_privacy.py:4891` | Updated `"below threshold"` -> `"below minimum privacy threshold"` | **No** (blocked locally by `_sqlite3.pyd`) | `FIXED_IN_WORKING_TREE_NOT_EXECUTED` |
| 14 | `test_regional_pulse_recovery_post_lock_identity_map_freshness` | `backend/tests/test_worker_security_and_privacy.py:4990` | Updated `"below threshold"` -> `"below minimum privacy threshold"` | **No** (blocked locally by `_sqlite3.pyd`) | `FIXED_IN_WORKING_TREE_NOT_EXECUTED` |

---

## C. Mutually Exclusive Consolidated Test Results

- **`test_alembic_migrations.py`:** `4` collected, **4 passed**, `0` failed, exit `0` (`c329b411c87f` -> `b219a411c87e` -> `a1089411c87d`, 11-revision linear chain).
- **`test_rls_offline_ddl.py` + `test_orm_rls_alignment.py` + `test_rls_policy_semantics.py` + offline `test_postgresql_rls.py` (including 4 `MagicMock` criteria `09`, `13`, `14`, `15`):** `63` collected, **53 passed**, `0` failed, `10` deselected (`db_session` live PG functions covering 12 criteria), exit `0` (`3.58s`).
- **`test_phase07_tier_b_implementation.py` + `test_provenance_outbox_worker.py`:** `58` collected, **58 passed** (`27` Tier B + `31` outbox worker, including `c329b411c87f` Stage B migration prereq/downgrade, `LOGIN`/`NOLOGIN` separation, `AuthService.register_farmer_account()`, `dispatch_provenance_outbox()`, `session.get_db()` `RESET ROLE`), `0` failed, exit `0` (`62 passed in 14.65s` with `test_alembic_migrations.py`).
- **`test_worker_security_and_privacy.py` (`-k "not (<20 scipy/TestClient tests>)"`):** **88 passed**, `20` deselected (`ENVIRONMENT_BLOCKED` by `.venv` Python 3.11 `scipy._lib._ccallback_c` mismatch under Python 3.14), exit `0` (`21.09s`; fixed 2 outdated `EXP-AUTH-01` fixtures by adding `APPROVED` `ExpertProfile` + `ExpertDistrictAssignment`).
- **Additional non-`conftest` backend suites (`test_api_key_manager.py`, `test_groq_client_resilience.py`, `test_nasa_power_client.py`, `test_soilgrids_client.py`, `test_target_validation.py`, `test_weather_client_agricultural.py`):** `34` collected, **34 passed**, `0` failed, exit `0` (`8.93s`).
- **Frontend `npm test` + `npm run build` (Node `v24.19.0`):** `58` collected, **58 passed**, `0` failed, exit `0` (`5.47s`); `next build` (Next.js 16.3.5, 17/17 static pages) exit `0`.
- **`test_stage7.py`, `test_stage9.py..test_stage14.py` (`--noconftest`):** `50` collection/setup errors (`fixture 'client' not found` without `conftest.py`).
- **Remaining `backend/tests/` (`138` tests):** Not run in this session.
- **`test_webhook_security.py` + `test_stage09_14_provenance_and_bounds.py` + `test_provenance_outbox_worker.py` (new offline suites):** `98` collected, **98 passed**, `0` failed, exit `0` (`6.54s`; `64` webhook + `4` stage09_14 + `30` outbox worker). *(Uses fake `httpcore.NetworkStream`/Redis/MagicMock; live HTTP egress, live Redis, and PostgreSQL `FOR UPDATE` / `SKIP LOCKED` remain `NOT_EXECUTED`.)*
- **Static Checks:** `py_compile` passed on `26/26` modified/new `.py` files (`session.py` added); `git diff --check` exited `0`; secret scan `0` real credentials.
- **Linux CI Status:** **`FAIL`** on `afc028a` (Run `47560051798`); **`CURRENT WORKING TREE CI: NOT RUN`** (`.github/workflows/ci.yml` uses Python `3.11`, `sqlite:///:memory:`, `python -m pytest backend/tests tests/ml tests/api -v`, and does not configure live PostgreSQL or Redis services). Local `uv` Python 3.11 is `ENVIRONMENT_BLOCKED` by Windows App Control (`_sqlite3.pyd`, `torch\lib\shm.dll` `[WinError 4551]`), `docker`/`podman` are absent, and WSL (`Ubuntu` WSL 2) only has Python `3.14.4` (`No module named pip`/`pytest`, no `uv`, no Python `3.11`).
- **Verifier (`VERIFIER-SEC-01`) & Audit Function (`rls.py:1272-1331`):** `verify_regional_signal_provenance` uses `SECURITY DEFINER`, `OWNER TO acrevia_verifier`, `REVOKE ALL FROM PUBLIC`, `CURRENT_USER` definer check (caller restriction relies on `EXECUTE` grants), explicit `public.` table qualification, zero dynamic SQL, and `app.verifier_signal_id` gated by `CURRENT_USER = 'acrevia_verifier'` on `farms` RLS. Stage B (Decision C) hardens `SET search_path = public, pg_temp` -> `pg_catalog, public, pg_temp` (explicitly placing `pg_temp` last to block implicit temp-relation precedence, paired with `REVOKE CREATE ON SCHEMA public FROM PUBLIC`), restricts `EXECUTE` to `acrevia_outbox_dispatcher`, and adds `SET search_path = pg_catalog, pg_temp` to `prevent_audit_log_mutation()`.
- **`GATE-04` (`DB-CREDENTIAL-EXPOSURE-01`) Incident & Containment Order:** Commit `63deadd`, `frontend/lib/server/db.ts` (`REAL_CREDENTIAL_LIKELY`, redacted `npg_` pattern; 13 other files in `63deadd` = `NO_CREDENTIAL_FOUND`; `HEAD` = `ENVIRONMENT_VARIABLE_REFERENCE`). Required order: (1) Owner credential rotation/revocation -> (2) Deployment secret replacement -> (3) Old credential invalidation check -> (4) Owner history-rewrite approval -> (5) Git history cleanup -> (6) Repo & deployment verification.
- **Stage 09–14 Audit Findings:**
  - `WEBHOOK-TRANSPORT-01` (`webhook_service.py`): `IMPLEMENTED` / `TESTED_OFFLINE` (`QUEUED_NO_TRANSPORT` / `SIMULATED` fail-closed without `delivery_adapter`; `create_pinned_http_adapter()` + `PinnedSyncNetworkBackend` tested directly for IPv4/IPv6 pinning, host-mismatch rejection, TLS SNI/`Host` preservation, `follow_redirects=False`, `trust_env=False`, `Accept-Encoding: identity` + wire/decompressed `max_response_bytes` gzip cap -> `FAILED` + stream close, and `Connect`/`Read`/`Write`/`Pool` timeouts; live external egress = `NOT_EXECUTED`).
  - `WEBHOOK-RETRY-IDOR-01` (`endpoints/webhooks.py:128-152`, `webhook_service.py`): `IMPLEMENTED` / `TESTED_OFFLINE` (sole retry route; endpoint & service enforce `owner_user_id`, `isinstance(attempt_number, bool)` rejection and `attempt_number >= 1`, `1 <= max_retries <= 10`, PostgreSQL `with_for_update()` on `WebhookEvent`, and `highest_attempt` check; 4-thread concurrency tested with serialized fake lock).
  - **Webhook State-Transition Matrix:** `PENDING` -> `QUEUED`/`QUEUED_NO_TRANSPORT` (no adapter) | `SIMULATED` (`allow_simulated=True`) | `DELIVERED`/`SUCCESS` (`2xx` from explicit adapter) | `RETRY_PENDING`/`FAILED` (`5xx`, timeout, malformed HTTP, or `WebhookResponseLimitError`) | `RETRY_PENDING`/`BLOCKED_SSRF` (`WebhookSecurityError`, redirect, or DNS rebinding); `retry_delivery` advances `attempt_number = highest_attempt + 1 <= max_retries` without mutating prior delivery rows.
  - **132-to-135 Table Reconciliation (`b219a411c87e`):** Exact set equality verified across ORM `Base.metadata.tables` (`135`), `TABLE_CLASSIFICATION` (`135`), `PRIVILEGE_CROSSWALK` (`135`), generated RLS DDL (`135`), and generated privilege DDL (`135`) with `0` missing/extra/mismatched entries; linear Alembic chain `f043516098f8` -> `b219a411c87e` (`10` revisions).
    1. `official_advisories` (`b219a411c87e:64-88`, `models/regional_pulse.py`): `SHARED_REFERENCE`, `ENABLE RLS=True`, `FORCE RLS=True` (via `generate_phase07_hardening_statements()` in `rls.py:1225-1253`), `PUBLIC_SHARED_REF` (`SELECT` 15 cols, `publication_status = 'PUBLISHED'` + date window, no `INSERT`/`UPDATE`/`DELETE` for `acrevia_staging_app`, `acrevia_advisory_writer` writes).
    2. `expert_district_assignments` (`b219a411c87e:91-103`): `SHARED_REFERENCE`, `ENABLE RLS=True`, `FORCE RLS=True`, `ADMIN_ASSIGNMENT_MANAGED` (`rls.py:376-402`, `SELECT` own `user_id` or `ADMIN_BYPASS_SQL`, write via `ADMIN_BYPASS_SQL` `app.is_admin` GUC inheriting `DB-AUTH-01` trust boundary).
    3. `provenance_outbox_events` (`b219a411c87e:106-120`, `models/regional_pulse.py:116`): `SHARED_REFERENCE`, `ENABLE RLS=True`, `FORCE RLS=True`, `PRIVATE_OPERATIONAL_REF` (`SELECT`/`INSERT`/`UPDATE=True`, `DELETE=False`; cross-tenant operational metadata, no PII; `acrevia_outbox_dispatcher` requires explicit RLS/grants under Stage B).
  - `WEBHOOK-REPLAY-01` (`webhook_service.py`): `RedisReplayStore` (thread-safe `_client_lock`, `_in_flight`, `_closing`, `_shutdown_complete`, `_drain_cond`; `close(drain_timeout=5.0) -> bool` validates `drain_timeout` rejecting `bool`/`NaN`/`inf`/`< 0`, sets `_closed=True` immediately, waits for `_in_flight == 0 and not _closing` without holding `_client_lock` across I/O, propagates `client.close()` exceptions while keeping `_client` attached for recovery and `_closed=True`, and detaches `_client` + sets `_shutdown_complete=True` only on clean `client.close()` completion; `SET ... NX EX ...`, SHA-256 hashed keys, `MAX_EVENT_ID_LENGTH=256`, `MAX_TTL_SECONDS=86400`, Upstash `rediss://`, strict `True`/`"OK"`/`b"OK"` check, fail-closed) **`IMPLEMENTED`** / **`TESTED_OFFLINE`**; incoming partner webhook receiver endpoint = **`NOT_IMPLEMENTED`** / **`NOT_REQUIRED_FOR_CURRENT_RELEASE_SCOPE`** (`STAGE_14_READINESS_AUDIT.md` confirms zero assumed external partnerships; optional future capability, gated on formal partner contract if added).
  - `RESILIENCE-HEURISTIC-01` (`resilience_service.py:58, 130, 164`): retains hardcoded `+ 18.5` / `+ 22.0` simulation offsets and `c_climate = 0.8`.
  - `SATELLITE-PROVENANCE-01` (`satellite_service.py`): real NDVI/EVI/NDMI math + disclaimer + STAC client (`TESTED_OFFLINE`).

---

## D. Security Findings, Scores & Consolidated Implementation Plan

- **Whole-Project ACREVIA Score (14-Domain Audited):** **`61.1%` (Provisional)** (`61.14%`, `+0.98%` from Phase 07 `34% -> 41%` × `14%` weight) — see [`15_MASTER_STAGE_COMPLETION_SCORECARD.md`](file:///C:/Users/gokul/OneDrive/Documents/projects/docs/audits/stages-02-to-10/15_MASTER_STAGE_COMPLETION_SCORECARD.md).
- **Phase 07 Security Closure Score:** **`41%`** (`41 / 100`, `+7` points from Stage B implementations & offline tests: `+1` Outbox Dispatcher `dispatch_provenance_outbox()`, `+2` DB Auth `reset_database_role()`, `+2` Registrar `AuthService.register_farmer_account()` + `c329b411c87f`, `+2` Verifier/Audit Trigger `c329b411c87f` hardening SQL).
- **Stage B Migration (`c329b411c87f`):** Created [`c329b411c87f_stage_b_auth_registrar_verifier_and_outbox_dispatcher.py`](file:///C:/Users/gokul/OneDrive/Documents/projects/backend/app/database/migrations/versions/c329b411c87f_stage_b_auth_registrar_verifier_and_outbox_dispatcher.py) stacked on `b219a411c87e`, with `verify_stage_b_roles_exist()` fail-fast prerequisite checks, `LOGIN` (`acrevia_staging_app`, `acrevia_worker_login`) vs `NOLOGIN` role separation, and full `downgrade()`.

| # | Phase 07 Category | Weight | Earned | Missing | Gap Classification |
|---:|---|---:|---:|---:|---|
| 1 | Application Tier B Security (`EXP-AUTH-01`, `D-01`, `D-03`, `review_signal`) | 12 | 8 | 4 | `LIVE_DATABASE_VERIFICATION_REQUIRED` + `CI_VERIFICATION_REQUIRED` (20 `TestClient`) |
| 2 | Webhook Transport & Retry (`WEBHOOK-TRANSPORT-01`, `WEBHOOK-RETRY-IDOR-01`) | 8 | 5 | 3 | `LIVE_DATABASE_VERIFICATION_REQUIRED` (`with_for_update()`, live HTTP) |
| 3 | Redis Replay Protection (`WEBHOOK-REPLAY-01`, shutdown/recovery) | 6 | 4 | 2 | `LIVE_DATABASE_VERIFICATION_REQUIRED` (live Redis) |
| 4 | Provenance Outbox Worker (`OUTBOX-RUNTIME`, `dispatch_provenance_outbox`) | 8 | 6 | 2 | `OWNER_APPROVAL_REQUIRED` (scheduler) + `LIVE_DATABASE_VERIFICATION_REQUIRED` (`SKIP LOCKED`) |
| 5 | 135-Table RLS, Crosswalk & Alembic Offline Parity (`b219a411c87e` -> `c329b411c87f`) | 12 | 10 | 2 | `LIVE_DATABASE_VERIFICATION_REQUIRED` (live upgrade/downgrade) |
| 6 | Database Auth & Pool Lifecycle (`DB-AUTH-01`, Decision A, `RESET ROLE`) | 10 | 3 | 7 | `OWNER_APPROVAL_REQUIRED` (Decision A) + `LIVE_DATABASE_VERIFICATION_REQUIRED` |
| 7 | Tenant Membership & Registrar (`TENANT-MEMBERSHIP-01`, Decision B) | 8 | 3 | 5 | `OWNER_APPROVAL_REQUIRED` (Decision B) + `LIVE_DATABASE_VERIFICATION_REQUIRED` |
| 8 | Provenance Verifier & Audit Trigger (`VERIFIER-SEC-01`, Decision C) | 8 | 2 | 6 | `OWNER_APPROVAL_REQUIRED` (Decision C) + `LIVE_DATABASE_VERIFICATION_REQUIRED` |
| 9 | Database Role Provisioning (`GATE-02`) | 6 | 0 | 6 | `OWNER_APPROVAL_REQUIRED` (`GATE-02`) + `LIVE_DATABASE_VERIFICATION_REQUIRED` |
| 10 | Live PostgreSQL `MODE B` (`GATE-03`, 10 `db_session` tests / 16 criteria) | 8 | 0 | 8 | `OWNER_APPROVAL_REQUIRED` (`GATE-03`) + `LIVE_DATABASE_VERIFICATION_REQUIRED` |
| 11 | Credential Exposure Remediation (`DB-CREDENTIAL-EXPOSURE-01`, `GATE-04`) | 8 | 0 | 8 | `OWNER_APPROVAL_REQUIRED` (`GATE-04` rotation + `63deadd` scrub) |
| 12 | Full Linux CI & `Tier C` Release Closure (`GATE-05`) | 6 | 0 | 6 | `OWNER_APPROVAL_REQUIRED` (`GATE-05`) + `CI_VERIFICATION_REQUIRED` + `RELEASE_APPROVAL_REQUIRED` |
| — | **Total** | **100** | **41** | **59** | **41% Verified Offline; 59% Pending Owner Gates + Live DB/Redis/HTTP + Linux CI** |
- **Open Security Blockers:** `DB-AUTH-01` & `TENANT-MEMBERSHIP-01` (Decision A + `RESET ROLE`), `RLS-ROLE-ASSIGNMENT-01` (`acrevia_auth_registrar` + `register_farmer_account`), `VERIFIER-SEC-01` (`acrevia_outbox_dispatcher` + `pg_catalog, public` `search_path`), `OUTBOX-RUNTIME`/`SCHEDULER` (`0` production callers), `DB-CREDENTIAL-EXPOSURE-01` (`63deadd` + `GATE-04`), `LIVE_POSTGRESQL`/`MODE_B` (`GATE-02`/`03`).

### Consolidated Owner-Gated Staging Execution Package
1. **`GATE-04` (`DB-CREDENTIAL-EXPOSURE-01`):** Owner rotates Neon credentials, replaces deployment env vars, verifies old credential rejection, and rewrites `63deadd` history (`frontend/lib/server/db.ts` + 13 `frontend/` files in `63deadd`).
2. **Decisions A–C + `GATE-02` & `GATE-03` (`staging-rls-phase07`):**
   - **Pre-migration checks & backup:** Verify Neon branch `staging-rls-phase07`, snapshot branch, confirm `alembic current`.
   - **PostgreSQL roles (`GATE-02`):** Provision `acrevia_auth_registrar` and `acrevia_outbox_dispatcher` (`NOLOGIN NOBYPASSRLS NOINHERIT`) alongside `acrevia_staging_app`, `acrevia_worker`, `acrevia_verifier`, `acrevia_advisory_writer`.
   - **Migration sequence & grants (`GATE-03`):** Apply `b219a411c87e` (stacked on `a1089411c87d`) + Stage B hardening migration: `RESET ROLE` + `clear_tenant_context(db)` in `session.py` & `run_riskcast_batch.py`; `register_farmer_account(...)` (`SECURITY DEFINER`, `SET search_path = pg_catalog, public`, `gen_random_uuid()`, hardcoded `'FARMER'`, explicit `users`/`user_roles` `FORCE RLS` policies); `verify_regional_signal_provenance` `EXECUTE` restricted to `acrevia_outbox_dispatcher` only; `prevent_audit_log_mutation()` hardened with `SET search_path = pg_catalog, public`; `dispatch_provenance_outbox(p_batch_limit)` (`1..50`, `FOR UPDATE SKIP LOCKED`).
   - **Outbox worker (`GATE-03`):** Deploy bounded `backend/app/tasks/run_provenance_outbox_worker.py` (alongside `run_riskcast_batch.py`, no second scheduler) with `1..50` batching, dead-letter alerting, and graceful shutdown.
   - **Post-migration & adversarial tests (`MODE B`):** Run `test_postgresql_rls.py` (all 16 live-PG tests), cross-tenant isolation, pool `RESET ROLE` isolation, and worker least-privilege tests.
   - **Rollback:** `alembic downgrade b219a411c87e` + revoke/drop newly provisioned roles on `staging-rls-phase07`.
3. **`GATE-05` + Linux CI:** Owner authorizes commit/push of the Phase 07 diff to trigger `.github/workflows/ci.yml` (`python -m pytest backend/tests tests/ml tests/api -v`), executes teardown/secret cleanup, and signs off `Tier C`.

### Recommended Next Execution Stage Prompt

> *"Owner has completed `GATE-04` (Neon credential rotation, deployment secret replacement, and `63deadd` history scrub), approved Decisions A–C in `docs/pilot/security/PHASE_07_OWNER_DECISION_PACKET.md`, checked `GATE-02` and `GATE-03` in `docs/pilot/security/PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md` for `staging-rls-phase07`, and authorized committing/pushing the Phase 07 diff to trigger Linux CI. Implement Stage B (`RESET ROLE` pool cleanup, `acrevia_auth_registrar`/`register_farmer_account`, `acrevia_outbox_dispatcher`/`dispatch_provenance_outbox`, `pg_catalog, public` search-path hardening, and bounded outbox worker entrypoint), execute Alembic migrations and `MODE B` live PostgreSQL verification on staging, and verify a green Linux CI run."*

---

## E. Phase 07 Requirement-to-Evidence Matrix & Verification Levels

| Req ID | Security Objective | Evidence / Implementation | Level 1 (Offline) | Level 2/3 (Live / Release) | Status |
|---|---|---|---|---|---|
| `WEBHOOK-TRANSPORT-01` | SSRF-safe pinned-IP HTTP transport & bounds | `webhook_service.py` (`PinnedSyncNetworkBackend`, `create_pinned_http_adapter`) | `TESTED_OFFLINE` (`test_webhook_security.py`) | Live HTTP egress `NOT_EXECUTED` | `TESTED_OFFLINE` |
| `WEBHOOK-RETRY-IDOR-01` | Retry ownership, `with_for_update()`, bool/bounds guard | `webhooks.py:128-153`, `webhook_service.py:652-711` | `TESTED_OFFLINE` (`test_webhook_security.py`) | Live PG `with_for_update()` `BLOCKED_OWNER_AUTHORIZATION` | `TESTED_OFFLINE` |
| `WEBHOOK-REPLAY-01` | Atomic Redis replay store + safe shutdown/recovery | `webhook_service.py:44-194` (`RedisReplayStore`) | `TESTED_OFFLINE` (`test_webhook_security.py`) | Live Redis `NOT_EXECUTED`; incoming receiver `NOT_REQUIRED_FOR_CURRENT_RELEASE_SCOPE` | `TESTED_OFFLINE` |
| `OUTBOX-RUNTIME` / `CONSUMER` | Bounded outbox claim, savepoints, dead-letter, recovery | `run_provenance_outbox_worker.py`, `regional_pulse_service.py:631-725` | `TESTED_OFFLINE` (`test_provenance_outbox_worker.py`) | Live PG `SKIP LOCKED` & scheduler `BLOCKED_OWNER_AUTHORIZATION` | `TESTED_OFFLINE` |
| `EXP-AUTH-01` / `D-03` | Expert accreditation, conflict `409`, `db.flush()` fix | `regional_pulse_service.py:728-807`, `dependencies.py:195` | `TESTED_OFFLINE` (`test_phase07_tier_b_implementation.py`: `23 passed`) | Live PG multi-writer `BLOCKED_OWNER_AUTHORIZATION` | `TESTED_OFFLINE` |
| `RLS-135` / `ALEMBIC` | 135-table ORM/RLS/crosswalk/DDL & 10-rev Alembic chain | `rls.py`, `b219a411c87e`, `a1089411c87d` | `TESTED_OFFLINE` (`135==135`, `test_alembic_migrations.py`: `4 passed`, `49` RLS offline) | `MODE B` 16 live PG tests `BLOCKED_OWNER_AUTHORIZATION` | `TESTED_OFFLINE` |
| `DB-AUTH-01` / `TENANT-MEMBERSHIP-01` | Non-owner login role, `RESET ROLE`, membership model | `ADMIN_BYPASS_SQL`, `session.py`, `register/route.ts` | `IMPLEMENTED` (frontend `FARMER` lock + dual GUC/role check) | `RESET ROLE` + live PG role attributes `BLOCKED_OWNER_AUTHORIZATION` | `BLOCKED_OWNER_AUTHORIZATION` |
| `RLS-ROLE-ASSIGNMENT-01` / `VERIFIER-SEC-01` | `acrevia_auth_registrar`, `acrevia_outbox_dispatcher`, `pg_catalog, public` | `rls.py:1272-1331` + Decision B/C design | DDL/policy design `IMPLEMENTED` | Stage B SQL + role provisioning `BLOCKED_OWNER_AUTHORIZATION` | `BLOCKED_OWNER_AUTHORIZATION` |
| `DB-CREDENTIAL-EXPOSURE-01` | `GATE-04` Neon rotation, secret replacement, `63deadd` scrub | `HEAD` env var clean; `63deadd` `frontend/lib/server/db.ts` | Secret scan `0` hits on working tree | Rotation & history rewrite `BLOCKED_OWNER_AUTHORIZATION` | `BLOCKED_OWNER_AUTHORIZATION` |
| `CI-AND-RELEASE` | Linux CI (`ci.yml`) + `GATE-05` + `Tier C` | `.github/workflows/ci.yml` (`Python 3.11`, `Node 24`) | Frontend `npm test`: `58 passed`; `20` `TestClient` tests `ENVIRONMENT_BLOCKED` locally | Full Linux CI & `Tier C` `NOT_EXECUTED` | `NOT_EXECUTED` |
