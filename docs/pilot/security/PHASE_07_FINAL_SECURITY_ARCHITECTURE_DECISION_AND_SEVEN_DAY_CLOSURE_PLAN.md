# ACREVIA — PHASE 07: FINAL SECURITY ARCHITECTURE DECISION, DEPENDENCY-ORDERED CLOSURE ROADMAP & SEVEN-DAY EXECUTION PLAN

**Programme:** ACREVIA — Agricultural Intelligence Platform  
**Target Geography:** Telangana, India (33 Administrative Districts)  
**Phase:** Phase 07 — PostgreSQL RLS Tenant Isolation, Regional Aggregation Privacy & Trusted Provenance  
**Target Completion Date:** 2 December 2026 (Planning Target)  
**Execution Mode:** `MODE A ONLY` — Local Repository Inspection, Security Architecture Decision, Dependency Analysis & Governance Documentation  
**Methodology:** Everything Claude Code (ECC): `PLAN → INSPECT → TRACE → ADVERSARIAL REVIEW → DOCUMENT → VERIFY`  
**Repository:** `https://github.com/gokul1599/ACREVIA`  
**Verified Baseline:** `84107a763a216a55aeadb1df7c2c7073d0074adb` on `main` (superseding `c9e334d14110e8a6e4c9b71b89cae3294288af0d`)  

---

## 1. EXECUTIVE DECISION

This document is the consolidated **`PRE-IMPLEMENTATION ARCHITECTURE DECISION AND CLOSURE ROADMAP`** for ACREVIA Phase 07. It reconciles all Phase 07 security audits committed at `84107a763a216a55aeadb1df7c2c7073d0074adb` without modifying application code or executing live database operations. The architecture design is **not yet fully proven**, and implementation is **not authorized**.

**Core Architectural Determination:**
1. **Trusted Provenance Verifier (`UNPROVEN — EXACT POLICY DESIGN REQUIRES DATABASE SECURITY REVIEW`):** Adding a standalone `PERMISSIVE FOR SELECT TO acrevia_verifier` policy **fails** because `farms`, `observations`, and `risk_alerts` carry `RESTRICTIVE FOR ALL TO PUBLIC` isolation policies (`backend/app/database/rls.py#L349-L361`). Inside a `SECURITY DEFINER` function owned by `acrevia_verifier` (`NOLOGIN NOSUPERUSER NOBYPASSRLS`), `CURRENT_USER` becomes `acrevia_verifier` while `SESSION_USER` remains `acrevia_staging_app` (`ADMIN_BYPASS_SQL` stays `FALSE`). However, **`CURRENT_USER::text = 'acrevia_verifier'` alone does not scope rows to one target signal**—without safe target-signal binding (without relying on an untrusted GUC or untrusted parameter), the verifier would become a general-purpose reader of evidence-linked rows across all signals/districts.
2. **Original Caller Identity & Expert Authorization (`REJECT` Current / `CONDITIONAL` Target):** Under the shared connection pool (`acrevia_staging_app`), **FastAPI JWT verification is the sole cryptographic source of `AUTHENTICATED APPLICATION USER`**. PostgreSQL sees `DATABASE SESSION PRINCIPAL` (`acrevia_staging_app`), not the JWT subject; mutable GUCs (`app.current_user_id`) and function parameters are not cryptographic proof of user identity. `ExpertProfile.districts_covered_json` and `verification_status` (`backend/app/models/expert_profile.py#L25-L32`) are currently unenforced (`EXP-AUTH-01`). Database-side `expert_district_assignments` + `APPROVED` checks provide defense in depth against buggy service code, not against SQL injection under `acrevia_staging_app`.
3. **Source-Mutation Serialization (`REJECT` Parent-Lock-Only / `CONDITIONAL` Target):** Parent `RegionalSignal FOR UPDATE` does not serialize `FarmService.update_farm()` (`backend/app/services/farm_service.py#L84-L103`) or `RiskService` updates, and `evidence_reference_id` is a `VARCHAR(100)` string without a database FK. Furthermore, **`SERIALIZABLE` on recovery alone does not make a mixed set of `READ COMMITTED` writers and `SERIALIZABLE` recovery fully serializable**. Either all participating writers + recovery must use a compatible isolation/serialization protocol, or an explicit source-version + locking protocol must provide equivalent guarantees.
4. **Seven-Day Feasibility (`NOT FEASIBLE WITH CURRENT AUTHORIZATION/DEPENDENCIES`):** Because `IMPLEMENTATION_STATUS` and `MODE_B_STATUS` are `NOT_AUTHORIZED`, four Owner Decisions (`D-01`..`D-03`, `DB-AUTH-01`), four execution gates (`GATE-02`..`GATE-05`), `DB-CREDENTIAL-EXPOSURE-01` secret rotation (`frontend/lib/server/db.ts#L10`), and full code/DDL remediation remain pending, 2 December 2026 cannot be met without immediate Owner authorization on Day 1–2.

```text
DESIGN_VERDICT: NOT_YET_PROVEN
IMPLEMENTATION_STATUS: NOT_AUTHORIZED
PHASE_07_STATUS: NOT_RELEASED
MODE_B_STATUS: NOT_AUTHORIZED
LIVE_POSTGRESQL_VERIFICATION: NOT_PERFORMED
CANONICAL_BLOCKER_CLOSURE: NONE
```

---

## 2. SCOPE AND BASELINE

- **Repository Root (`LOCAL_SOURCE_VERIFIED`):** `C:/Users/gokul/OneDrive/Documents/projects`
- **Active Branch (`LOCAL_SOURCE_VERIFIED`):** `main`
- **Local `HEAD` & `origin/main` (`LOCAL_SOURCE_VERIFIED`):** `84107a763a216a55aeadb1df7c2c7073d0074adb` (0 commits divergence; live GitHub network fetch not performed in Mode A).
- **Superseded Baseline:** `c9e334d14110e8a6e4c9b71b89cae3294288af0d` (commit `84107a7` added 7 updated governance matrices and 20 Phase 07 assurance reports in `docs/pilot/security/`, with 0 changes to application code, models, migrations, or tests).
- **Working Tree (`LOCAL_SOURCE_VERIFIED`):** Clean prior to creating this single deliverable (`git status --short` shows only this file).

---

## 3. EVIDENCE METHODOLOGY

Every claim in this plan is classified strictly using the following evidence tags:
- `LOCAL_SOURCE_VERIFIED`: Directly observed in local workspace files at `84107a763a216a55aeadb1df7c2c7073d0074adb`.
- `PUBLIC_SOURCE_VERIFIED`: Verified at pinned public commit `c9e334d14110e8a6e4c9b71b89cae3294288af0d` (source code unchanged in `84107a7`).
- `STATIC_SQL_SEMANTICS`: Derived from PostgreSQL 16 engine rules (`rowsecurity.c`, `analyze.c`) applied to generated DDL.
- `TEST_EXECUTION_VERIFIED`: Offline unit tests executed and observed (live PostgreSQL tests: none run in Mode A).
- `USER_REPORTED`: Reported by user without independent live remote verification.
- `INFERENCE`: Architectural or risk inference from verified code paths.
- `NOT_ESTABLISHED`: Claimed in older reports without supporting source/catalog evidence.
- `LIVE_DATABASE_UNVERIFIED`: Live Neon/PostgreSQL catalog, role attributes, ACLs, and runtime behavior (`NOT_PERFORMED`).

---

## 4. CURRENT STATE (VERIFIED VS. UNVERIFIED & SUPERSEDED FINDINGS)

| Area | Verified Source Reality (`LOCAL_SOURCE_VERIFIED` / `PUBLIC_SOURCE_VERIFIED`) | Superseded / Erroneous Earlier Claims Reconciled |
| :--- | :--- | :--- |
| **GUC Lifecycle** | `get_current_user()` (`dependencies.py#L56,74`) sets `app.current_tenant_id = ''` when `tenant_id=None`. `recover_signal()` never calls `verify_farm_access()`. | Earlier claims that `app.current_user_districts` or `app.current_user_role` exist in code are **`NOT_ESTABLISHED`** (0 occurrences in repo). |
| **RLS Policy Composition** | `farms`, `observations`, `risk_alerts` have `PERMISSIVE FOR ALL TO PUBLIC` + `RESTRICTIVE FOR ALL TO PUBLIC` (`rls.py#L342-L361`). `regional_signals` / `evidences` have `FOR SELECT` + `FOR ALL` (`rls.py#L955-L968`). | Earlier claim that `SELECT FOR UPDATE` fails due to a missing `UPDATE` policy is superseded (`FOR ALL` already applies); earlier claim that `PERMISSIVE TO acrevia_verifier` suffices is refuted (`RESTRICTIVE TO PUBLIC` blocks it). |
| **Admin Bypass** | `ADMIN_BYPASS_SQL` (`rls.py#L23-L27`) requires `SESSION_USER` and `CURRENT_USER` in `('neondb_owner', 'acrevia_admin')` AND `app.is_admin = 'true'`. | Application `ADMIN` on `acrevia_staging_app` cannot satisfy `ADMIN_BYPASS_SQL`; `SECURITY DEFINER` does not change `SESSION_USER`. |
| **Row Locking & Privileges** | `recover_suppressed_signal()` (`regional_pulse_service.py#L434-L512`) uses `FOR UPDATE` on parent and `FOR SHARE` on evidence/sources (`ROW SHARE` table lock). `PRIVILEGE_CROSSWALK` (`rls.py#L1002`) sets `UPDATE=True` on `regional_signal_evidences`, and `a1089411c87d` does not invoke `generate_privilege_grants_ddl()`. | Earlier labeling of `FOR UPDATE` as table-level `ExclusiveLock`, `FOR SHARE` as `ShareLock`, `TimestampMixin.updated_at` as `clock_timestamp()` (actually Python `datetime.now(timezone.utc)` in `base.py#L28`), and evidence as currently immutable are all superseded. |
| **Credential Exposure** | `frontend/lib/server/db.ts#L10` still contains a hard-coded Neon URI fallback with embedded administrative credentials. | Earlier claim that `DB-CREDENTIAL-EXPOSURE-01` was remediated and verified is **rejected**; blocker remains **OPEN**. |
| **Live PostgreSQL State** | `acrevia_staging_app`, `acrevia_verifier`, `acrevia_worker`, active `pg_policies`, and live ACLs are **`LIVE_DATABASE_UNVERIFIED`**. | GATE-01 documentation approval (2026-11-10) does not prove physical Neon branch provisioning (`GATE01-PROV-01`). |

---

## 5. ARCHITECTURE DECISION

### 5.1 Consolidated Architecture Decision Matrix

| Architecture Component | Current Design | Decision | Reason | Security Invariant | Required Changes | Dependencies | Verification Evidence | MODE B Authorization |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **A. Trusted Provenance Verifier & Restrictive RLS** | Direct app queries in `recover_suppressed_signal()` with `app.current_tenant_id=''` | **`UNPROVEN — EXACT POLICY DESIGN REQUIRES DATABASE SECURITY REVIEW`** | Standalone `PERMISSIVE TO acrevia_verifier` is blocked by `RESTRICTIVE TO PUBLIC`; `CURRENT_USER='acrevia_verifier'` alone does not scope to one target signal without risking broad evidence-linked reads | Verifier reads only authorized target signal & evidence rows without becoming a general-purpose reader | Complete Verifier Security Design Contract (Section 5.3) including explicit `GRANT SELECT`, schema-qualified refs, `SET search_path=public, pg_temp`, `REVOKE ALL FROM PUBLIC`, and safe target-signal binding | `DB-AUTH-01` extension, `GATE-02`, `GATE-03` | Live PG catalog (`pg_proc`, `pg_policies`), cross-signal/cross-tenant & `pg_temp` tests (`LIVE_DATABASE_UNVERIFIED`) | `NOT AUTHORIZED` |
| **B. Original Caller Identity & Expert Authorization** | `require_roles(ADMIN, AGRICULTURAL_EXPERT)` checks `user_roles` only; ignores `ExpertProfile` | **`REJECT`** (Current) / **`CONDITIONAL`** (Target) | PostgreSQL cannot independently authenticate JWT under shared `acrevia_staging_app` pool; `districts_covered_json` & `verification_status` (`APPROVED`, `SUSPENDED`, `REVOKED`) unenforced (`EXP-AUTH-01`) | FastAPI JWT is the cryptographic source of `AUTHENTICATED APPLICATION USER`; DB checks add defense in depth only | Separate `AUTHENTICATED APPLICATION USER`, `DATABASE SESSION PRINCIPAL`, and `SECURITY DEFINER FUNCTION OWNER` (Section 5.4); normalize `expert_district_assignments` + enforce `APPROVED` status | `D-03`, `DB-AUTH-01`, schema & auth edits | Unit & staging tests across all 8 expert/district states | `NOT AUTHORIZED` |
| **C. Source-Mutation Serialization & Outbox** | Parent `RegionalSignal FOR UPDATE` + client `FOR SHARE`; no provenance outbox | **`REJECT`** (Parent-only) / **`CONDITIONAL`** (Target) | Parent lock does not block `FarmService.update_farm()` or `RiskService`; `SERIALIZABLE` on recovery alone does not serialize mixed `READ COMMITTED` writers | Compatible isolation/versioning across all writers + transactional outbox + reader blocking on pending invalidation | Implement full 12-point Serialization & Mutation Contract (Section 5.5); keep missing writer gaps (`Observation` update/delete, `Farm` archival) visible | Source service edits, outbox table, `acrevia_worker` | Mixed-writer concurrency, `40001` retry cleanup, & pending-invalidation tests | `NOT AUTHORIZED` |
| **D. Append-Only Evidence Retention** | `cascade="all, delete-orphan"`, `ondelete="CASCADE"`, `PRIVILEGE_CROSSWALK` `UPDATE=True` | **`CONDITIONAL`** | Current ORM/FK/crosswalk allow deletion/mutation; `REVOKE UPDATE/DELETE` binds runtime roles only, not `neondb_owner`, table owners, or superusers | Runtime roles cannot `UPDATE`/`DELETE` `regional_signal_evidences`; privileged-role exceptions explicitly bounded | `passive_deletes="all"`, `cascade="save-update, merge"`, FK `ON DELETE RESTRICT`, revoke `UPDATE`/`DELETE` from runtime roles, remove `FOR SHARE`, evaluate `BEFORE UPDATE OR DELETE` trigger (Section 5.6) | ORM & migration edits, `DB-GRANT-APPLY-01` (`PROPOSED — OWNER APPROVAL REQUIRED`) | `42501` on runtime DML; `23001` on parent delete; trigger test | `NOT AUTHORIZED` |
| **E. Privacy & Aggregation** | `MINIMUM_DISTINCT_FARMS_THRESHOLD = 3` in code; `< 3` count leaked in `HTTP 400` (`L550`) | **`CONDITIONAL`** | `N >= 3` is **`PROPOSED TECHNICAL PARAMETER — PENDING D-01 OWNER APPROVAL`**; exact `< 3` errors & unkeyed repeated queries enable differencing | Non-privileged callers see zero signals `< 3`; `< 3` counts masked; rate limits keyed by `user_id` + query dimensions | Mask `< 3` counts in error responses, enforce stable signal windows, define rate-limit keys `(user_id, district, crop_id, window)`, audit-log verifier calls | `D-01`, `D-02`, service/schema edits | Differencing, threshold-masking, & rate-limit tests | `NOT AUTHORIZED` |
| **F. Credential & Privilege Closure** | Hard-coded URI fallback in `frontend/lib/server/db.ts#L10`; grants unapplied in `a1089411c87d` | **`REJECT`** (Current) / **`CONDITIONAL`** (Target) | Exposed administrative URI (`DB-CREDENTIAL-EXPOSURE-01`); `REVOKE CREATE ON SCHEMA public FROM PUBLIC` impact on Alembic/extensions unverified | Zero literal secrets; env-only fail-closed DB config; least-privilege schema & object grants | Rotate `neondb_owner` in Neon; remove `db.ts#L10` fallback; separate runtime/worker/verifier/migration roles; assess schema vs object privilege impact on Alembic (Section 5.7) | Owner secret rotation, `DB-AUTH-01`, `DB-GRANT-APPLY-01`, `GATE-02`, `GATE-03` | Fail-closed startup test, secret scan, Alembic migration regression test, live ACL probe | `NOT AUTHORIZED` |

### 5.2 Policy-Composition Truth Table (`STATIC_SQL_SEMANTICS` / `LIVE_DATABASE_UNVERIFIED`)

| Principal | `SESSION_USER` | `CURRENT_USER` | `app.current_tenant_id` | Current `RESTRICTIVE TO PUBLIC` Result | Target Amended `RESTRICTIVE` + `SECURITY DEFINER` Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Ordinary App User (Farmer)** | `acrevia_staging_app` | `acrevia_staging_app` | `<own_farm_id>` | Own farm rows only | Own farm rows only (`REVOKE EXECUTE` on verifier or district check blocks) |
| **Application ADMIN** | `acrevia_staging_app` | `acrevia_staging_app` | `''` (`app.is_admin='true'`) | **0 rows** (`ADMIN_BYPASS_SQL=FALSE`) | Calls verifier fn $\to$ aggregate output only; 0 raw tenant rows |
| **Dedicated Verifier (`acrevia_verifier`)** | `acrevia_staging_app` | `acrevia_verifier` | `''` | **0 rows** (`PERMISSIVE` blocked by `RESTRICTIVE TO PUBLIC`) | `UNPROVEN — EXACT POLICY DESIGN REQUIRES DATABASE SECURITY REVIEW` (must bind strictly to target signal without untrusted GUC/param) |
| **Function Owner (`acrevia_verifier`, `NOLOGIN`)** | Cannot log in | `acrevia_verifier` | N/A | Cannot connect directly | Cannot connect directly (`NOLOGIN`) |
| **Unauthorized DB Principal** | `unpriv_role` | `unpriv_role` | Any / spoofing | **0 rows** | **0 rows** + `42501` on verifier (`REVOKE ALL FROM PUBLIC`) |

### 5.3 Verifier Security Design Contract (`UNPROVEN — EXACT POLICY DESIGN REQUIRES DATABASE SECURITY REVIEW`)
To prevent the verifier from becoming a general-purpose reader of evidence-linked rows across all signals/districts, the design separates seven distinct layers:
1. **Function Authorization:** FastAPI `require_roles` + `ExpertProfile.verification_status = 'APPROVED'` + district check before calling DB verifier.
2. **Function Parameter Validation:** Validate `p_signal_id VARCHAR(36)` non-null UUID format and existence in `regional_signals`.
3. **RLS Row Visibility:** Existing `RESTRICTIVE TO PUBLIC` policies on `farms`, `observations`, and `risk_alerts` cannot be overridden by a standalone `PERMISSIVE` policy. Amending `RESTRICTIVE` with `CURRENT_USER::text = 'acrevia_verifier'` **alone** is unsafe because it lacks single-signal scoping; binding via an untrusted GUC or untrusted parameter is also unsafe. Exact safe predicate = **`UNPROVEN — EXACT POLICY DESIGN REQUIRES DATABASE SECURITY REVIEW`**.
4. **Evidence-to-Signal Association:** Join `regional_signal_evidences` strictly on `signal_id = p_signal_id` and valid `evidence_type`.
5. **Tenant & District Isolation:** Enforce `LOWER(TRIM(f.district)) = LOWER(TRIM(s.district))` and `f.is_archived = FALSE` inside the verifier; never project `farm_id` or farmer PII.
6. **Explicit Table & Column Privileges (`acrevia_verifier`, `NOLOGIN NOSUPERUSER NOBYPASSRLS`):** Must receive explicit `GRANT SELECT` on `public.regional_signals` (`id, district, observed_start_date, observed_end_date`), `public.regional_signal_evidences` (`signal_id, evidence_type, evidence_reference_id`), `public.observations` (`id, farm_id, created_at`), `public.risk_alerts` (`id, farm_id, created_at`), `public.farms` (`id, district, is_archived`), and `public.expert_district_assignments`—with zero `INSERT/UPDATE/DELETE` privileges.
7. **Function `EXECUTE` & Hardening:** `SET search_path = public, pg_temp`, schema-qualified `public.*` references, `REVOKE ALL ON FUNCTION ... FROM PUBLIC`, narrow `GRANT EXECUTE` to `acrevia_staging_app` / `acrevia_worker` only, and live PostgreSQL policy-composition tests before acceptance.

### 5.4 Caller Identity & Expert Authorization Boundary
- **Three Distinct Identities:**
  1. **`AUTHENTICATED APPLICATION USER`:** Established exclusively by FastAPI JWT verification (`get_current_user()`).
  2. **`DATABASE SESSION PRINCIPAL`:** The shared PostgreSQL pool login (`acrevia_staging_app`), reflected in `SESSION_USER`.
  3. **`SECURITY DEFINER FUNCTION OWNER`:** `acrevia_verifier` (`CURRENT_USER` inside the verifier function).
- **Shared-Pool Limitations:** PostgreSQL does not receive the JWT subject as an independently authenticated database identity. A user ID in a mutable GUC (`app.current_user_id`) or a function parameter is not cryptographic proof of user identity, and `SESSION_USER` identifies `acrevia_staging_app`, not the JWT user.
- **Correct Boundary:** FastAPI JWT verification is the cryptographic source of authenticated application identity. Database-side `expert_district_assignments` + `APPROVED` checks provide defense in depth against buggy service code, not against SQL injection under `acrevia_staging_app`. Stronger DB-authenticated user identity would require a separate architecture decision (`DB-AUTH-01` extension) and Owner approval.
- **Expert States (`DESIGN_PROPOSAL`):** `APPROVED` + matching active district $\to$ permitted; `APPLICATION_SUBMITTED`, `UNDER_REVIEW`, `SUSPENDED`, `REVOKED`, missing profile, invalid district, or changed district assignment $\to$ fail closed (`HTTP 403`).

### 5.5 Source-Mutation Serialization & Outbox Contract
- **Mixed Isolation Limitation (`STATIC_SQL_SEMANTICS`):** `SERIALIZABLE` on recovery alone does **not** make a mixed set of `READ COMMITTED` writers (`FarmService.update_farm()`, `ObservationService`, `RiskService`) and `SERIALIZABLE` recovery fully serializable. Either (a) all participating writers and recovery use a compatible isolation/serialization protocol, or (b) an explicit source-version and locking protocol provides equivalent guarantees.
- **12-Point Contract (`DESIGN_PROPOSAL`):** (1) Defined version column on every source table; (2) atomic transactional link between source mutation and invalidation intent; (3) every relevant writer participates (current gaps: `Observation` update/delete and `Farm` archival lack service endpoints yet permit DML in `PRIVILEGE_CROSSWALK`); (4) evidence creation and recovery share the same consistency model; (5) pending invalidation blocks or forces revalidation on public/expert reads; (6) deletion and district/tenant reassignment covered; (7) phantom insertions analyzed; (8) ascending-ID deadlock ordering defined; (9) `40001` retries bounded; (10) retries reset SQLAlchemy `Session` state cleanly; (11) retried transactions do not duplicate `AuditLog` or outbox rows; (12) outbox worker failure/lag fails closed rather than leaving stale evidence usable.

### 5.6 Append-Only Evidence Threat Model
- Distinguishes ORM (`passive_deletes="all"`), FK (`ON DELETE RESTRICT`), runtime-role `REVOKE UPDATE/DELETE`, table ownership, schema ownership, migration privileges, `SUPERUSER`/`BYPASSRLS`, and DB trigger enforcement.
- **Threat Model Reality:** Runtime-role revocation blocks `acrevia_staging_app` and `acrevia_worker`, **not** `neondb_owner`, table owners, `acrevia_admin`, or `SUPERUSER` roles. A `BEFORE UPDATE OR DELETE` trigger on `regional_signal_evidences` is evaluated as an additional defense-in-depth control, but still does not protect against `SUPERUSER` or `ALTER TABLE ... DISABLE TRIGGER` by the table owner. `DB-GRANT-APPLY-01` remains `PROPOSED — OWNER APPROVAL REQUIRED`.

### 5.7 `PUBLIC` Schema Privileges & Migration Impact
- Distinguishes schema privileges (`CREATE`/`USAGE` on `public`) from object privileges (`SELECT`/`UPDATE` on tables/functions).
- Before executing `REVOKE CREATE ON SCHEMA public FROM PUBLIC`, engineering must verify Alembic migration principal ownership (`acrevia_admin` vs `neondb_owner`), extension installation workflows (`pgvector` in `requirements.txt`), and runtime dependencies so legitimate migrations do not fail. No privilege changes are authorized in Mode A.

---

## 6. ARCHITECTURE ALTERNATIVES

1. **Option 1 — Tightly Constrained Role-Aware Restrictive Policy (without `SECURITY DEFINER`):** Exposes raw farmer PII to `acrevia_staging_app` on any SQLi/route defect. **Rejected**.
2. **Option 2 — Dedicated Trusted Verification Interface (Separate Worker/Gateway):** Requires `acrevia_worker_login` $\to$ `SET ROLE acrevia_worker` and introduces sync RPC or eventual-consistency drift. **Conditional** for async outbox reconciliation only.
3. **Option 3 — `SECURITY DEFINER` Function + Role-Aware `RESTRICTIVE` Policy (Target Candidate):** **`UNPROVEN — EXACT POLICY DESIGN REQUIRES DATABASE SECURITY REVIEW`** until Section 5.3 predicate scoping and live PG tests are proven. *(`SECURITY INVOKER` is **Rejected** because it hits the empty-GUC `RESTRICTIVE` wall.)*

---

## 7. SECURITY INVARIANTS

1. No runtime web role (`acrevia_staging_app`) or worker role (`acrevia_worker`) may possess `SUPERUSER`, `BYPASSRLS`, or unrestricted cross-tenant `SELECT`.
2. A `PERMISSIVE` policy never overrides a `RESTRICTIVE TO PUBLIC` policy; all policy proofs must evaluate the full `AND`/`OR` effective predicate.
3. Under shared pooling (`acrevia_staging_app`), FastAPI JWT verification—not mutable GUCs—is the cryptographic source of `AUTHENTICATED APPLICATION USER`.
4. `regional_signal_evidences` runtime append-only controls (`passive_deletes="all"`, `ON DELETE RESTRICT`, runtime `REVOKE UPDATE/DELETE`) do not bind `neondb_owner`/table owners/superusers.
5. Zero hard-coded database credentials may exist in source; missing `DATABASE_URL` must fail closed.

---

## 8. CANONICAL BLOCKER RECONCILIATION (ALL 15 PRESERVED)

| Blocker ID | Current Status | Evidence | Root Cause | Dependency | Required Remediation | Verification Criteria | Owner / Action | Earliest Stage | Mode A? | Mode B / Owner Auth? |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`RLS-WRITE-AUTH-01`** | `ACTIVE_BLOCKER` | `rls.py#L921-L930` (`LOCAL_SOURCE_VERIFIED`) | Broad `FOR ALL` write policy lacks status `WITH CHECK` | `D-01`, `DB-AUTH-01` | Decompose into command-scoped `FOR SELECT` / `FOR UPDATE` policies | Live `pg_policies` + negative `UPDATE` tests | Owner + Dev | Day 3–5 | Design only | Yes (Gate-03/04) |
| **`RLS-ROLE-ASSIGNMENT-01`** | `ACTIVE_BLOCKER` | `rls.py#L280-L291` (`LOCAL_SOURCE_VERIFIED`) | Session GUCs mutable via `set_config` in shared session | `DB-AUTH-01` | Separate DB roles + verifier boundary (or separate DB auth ADR) | Negative GUC-spoof test in staging | Owner + Dev | Day 2–5 | Design only | Yes (Gate-02/04) |
| **`DB-AUTH-01`** | `OWNER_DECISION_REQUIRED` | `PHASE_07_TRUSTED_WRITER_ARCHITECTURE_DECISION_RECORD.md` | Role architecture for writer/verifier/worker unapproved | Owner Decision | Approve `acrevia_staging_app`, `acrevia_verifier`, `acrevia_worker_login`/`acrevia_worker` | Signed `DB-AUTH-01` ADR | Project Owner | Day 1 | Decision only | Yes (Gate-02) |
| **`DB-CREDENTIAL-EXPOSURE-01`** | **`OPEN`** | `frontend/lib/server/db.ts#L10` (`PUBLIC_SOURCE_VERIFIED`) | Hard-coded Neon URI fallback with embedded credentials | Owner Neon access | Rotate `neondb_owner` in Neon; remove `db.ts#L10` fallback | Rotation record + fail-closed startup test | Project Owner | Day 1–2 | Plan only | Owner Cloud Action |
| **`APP-ROLE-SELF-SELECT-01`** | `ACTIVE_BLOCKER` | `rls.py#L378-L389` (`LOCAL_SOURCE_VERIFIED`) | `user_roles` policy trusts mutable `app.current_user_id` | `RLS-ROLE-ASSIGNMENT-01` | Restrict `user_roles` DML; bind role checks securely | Cross-user `user_roles` write rejection test | Dev + Owner | Day 2–5 | Design only | Yes (Gate-03/04) |
| **`EXP-AUTH-01`** | `ACTIVE_BLOCKER` | `expert_profile.py#L25-L32` (`LOCAL_SOURCE_VERIFIED`) | `districts_covered_json` & `verification_status` unenforced | `D-03`, Schema | Normalize district table + enforce `APPROVED` status | 8-state expert auth test matrix | Dev + Owner | Day 2–5 | Design only | Yes (Gate-03/04) |
| **`CASCADE-ROLE-DEL-01`** | `ACTIVE_BLOCKER` | `rls.py`, `a1089411c87d` (`LOCAL_SOURCE_VERIFIED`) | Role lifecycle DDL unprovisioned/untested | `DB-AUTH-01`, `GATE-02` | Migration-safe role grants + schema privilege check | Staging role creation/retention check | Dev + Owner | Day 3–6 | Design only | Yes (Gate-02/03) |
| **`TENANT-MEMBERSHIP-01`** | `ACTIVE_BLOCKER` | `dependencies.py#L56`, `rls.py#L349` (`LOCAL_SOURCE_VERIFIED`) | Empty `app.current_tenant_id` filters source rows to 0 | `DB-AUTH-01`, Verifier | Proven `RESTRICTIVE` policy + `verify_regional_signal_provenance()` | Staging recovery & cross-tenant isolation probe | Dev + Owner | Day 3–6 | Design only | Yes (Gate-03/04) |
| **`OWNER-AUTH-01`** | `ACTIVE_BLOCKER` | `PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md` | `GATE-02`..`GATE-05` unchecked | Project Owner | Explicit Owner sign-off on Gates 02–05 | Signed register | Project Owner | Day 1–2 | Request only | Required for Mode B |
| **`DB-RLS-01`** | `ACTIVE_BLOCKER` | `a1089411c87d` (`LOCAL_SOURCE_VERIFIED`) | Migration unexecuted on live PostgreSQL | `GATE-03`, `GATE-04` | Execute migration & `verify_staging_rls.py` in Mode B | Live `pg_policies` & `relforcerowsecurity` reflection | Dev + Owner | Day 6 | Blocked | Yes (Gate-03/04) |
| **`WRK-DISP-01`** | `ACTIVE_BLOCKER` | `backend/app/tasks/` (`LOCAL_SOURCE_VERIFIED`) | No Regional Pulse outbox worker implemented | `DB-AUTH-01`, Outbox | Implement outbox emitters + `acrevia_worker` consumer | Worker `SKIP LOCKED` & crash-recovery tests | Dev + Owner | Day 4–6 | Design only | Yes (Gate-02/04) |
| **`RES-PULSE-01`** | `ACTIVE_BLOCKER` | `regional_pulse_service.py#L476` (`LOCAL_SOURCE_VERIFIED`) | Provenance recalculation returns 0 under `FORCE RLS` | Verifier + `D-01` | Verifier function + pending `D-01` threshold + `< 3` masking | Staging threshold & differencing tests | Dev + Owner | Day 4–6 | Design only | Yes (Gate-04) |
| **`RES-PULSE-02`** | `ACTIVE_BLOCKER` | `farm_service.py#L84-L103` (`LOCAL_SOURCE_VERIFIED`) | Parent lock does not serialize `update_farm()` / source DML | Concurrency ADR | Compatible writer/recovery isolation + versioning + outbox | Concurrent `update_farm` + recovery test | Dev + Owner | Day 4–6 | Design only | Yes (Gate-04) |
| **`GATE01-PROV-01`** | `ACTIVE_BLOCKER` | `PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md` | `staging-rls-phase07` vs `staging-rls-phase05` mismatch; branch unverified | Owner Clarification | Reconcile branch name & verify Neon branch in Mode B | Owner addendum + Neon branch probe | Project Owner | Day 1 / Day 6 | Request only | Yes (Mode B) |
| **`RES-PULSE-READ-01`** | `ACTIVE_BLOCKER` | `rls.py#L901`, `regional_pulse.py#L68` (`LOCAL_SOURCE_VERIFIED`) | Farmer GET read boundary & write-on-read unverified live | `D-01`, `GATE-04` | Command-scoped `FOR SELECT` + read-only GET path | Farmer GET & replica-read tests in staging | Dev + Owner | Day 5–6 | Design only | Yes (Gate-04) |

---

## 9. RESIDUAL-RISK RECONCILIATION (ALL 5 PRESERVED)

- **`RES-PULSE-01` (MEDIUM):** Role-global expert/researcher evidence access without district scoping (`rls.py#L910-L920`).
- **`RES-PULSE-02` (MEDIUM):** Multi-query snapshot/concurrency skew under `READ COMMITTED`.
- **`RES-PRIMARY-ROUTING-01` (MEDIUM):** Write-on-read GET routes failing on read replicas (`25006`).
- **`RES-REPLICA-LAG-01` (LOW):** Read-replica lag serving stale signal states.
- **`RES-FREE-TEXT-01` (LOW):** Unredacted PII risk in free-text fields.
- **`DB-GRANT-APPLY-01`:** Preserved separately as **`PROPOSED — OWNER APPROVAL REQUIRED`**.

---

## 10. OWNER DECISIONS

| Decision | Needed | Options | Security Implications | Operational Implications | Approver | Evidence Needed | Work Blocked |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`D-01`** | Official Advisory Public Visibility vs threshold (`N >= 3` is `PROPOSED TECHNICAL PARAMETER — PENDING D-01 OWNER APPROVAL`) | A (Universal $N \ge 3$), B (Separate `official_advisories`), C (Conditional exception), D (Privileged only) | Option C unsafe without hardened writer (`RLS-WRITE-AUTH-01`) | Determines public schema & GET query filtering | Project Owner | Signed selection in Decision Record | `RLS-WRITE-AUTH-01`, `RES-PULSE-READ-01`, `RES-PULSE-01` |
| **`D-02`** | Source Authenticity & Terminology | A (Transparent label), B (Internal only), C (PKI-signed) | Prevents spoofing official advisories | UI & API schema labeling | Project Owner | Signed selection in Decision Record | Official advisory workflow |
| **`D-03`** | Agronomic Peer-Review Workflow | A (Direct expert), B (Dual-expert review), C (Admin-gated) | Governs `EXP-AUTH-01` & recovery authority | Expert onboarding & review latency | Project Owner | Signed selection in Decision Record | `EXP-AUTH-01`, recovery endpoint |
| **`DB-AUTH-01`** | Trusted Writer, Verifier & Worker Identity | Extend ADR for `acrevia_staging_app`, `acrevia_verifier`, `acrevia_worker_login`/`acrevia_worker` | Eliminates shared-role privilege escalation & `BYPASSRLS` | Requires 3 role/login pairs + `SET ROLE` | Project Owner | Signed `DB-AUTH-01` addendum | `GATE-02`, verifier DDL, `WRK-DISP-01` |

---

## 11. DEPENDENCY GRAPH

```mermaid
flowchart TD
    D["Day 1: Owner Decisions (D-01..03, DB-AUTH-01, GATE01-PROV-01)<br/>+ Neon Secret Rotation (DB-CREDENTIAL-EXPOSURE-01)"] --> G2["Day 2: Owner Signs GATE-02..05 + Code Auth"]
    G2 --> IMP["Days 3-5: Authorized Local Implementation<br/>(RLS Policy, Verifier Fn, Expert Auth, Outbox, ORM, db.ts fix)"]
    IMP --> UT["Day 5: Offline Unit & AST Verification"]
    UT --> STG["Day 6 (MODE B): Provision Roles, Run Migration, Run verify_staging_rls.py"]
    STG --> REL["Day 7: Evidence Reconciliation & Release Gate Decision"]
```

---

## 12. SEVEN-DAY CLOSURE SCHEDULE (25 NOVEMBER – 2 DECEMBER 2026)

| Day | Objective | Tasks | Dependency | Responsible | Deliverable | Acceptance Criteria | Stop Condition | Mode |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Day 1 (25 Nov)** | Architecture & prerequisite reconciliation | Reconcile this plan; request Owner decisions (`D-01..03`, `DB-AUTH-01`, `GATE01-PROV-01`, `GATE-02..05`) & Neon secret rotation | Baseline `84107a7` | Security Architect + Owner | Owner decision packet | All decision options & branch discrepancy presented | Any unauthorized code/DB change | `MODE A` |
| **Day 2 (26 Nov)** | Owner approvals & credential rotation | Owner signs `D-01..03`, `DB-AUTH-01`, `GATE-02..05`, rotates `neondb_owner` in Neon, grants implementation authorization | Day 1 | Project Owner | Signed register + rotation evidence | Attributable signatures & rotation proof | Owner approvals withheld $\to$ **STOP before Day 3** | `MODE A` + Owner Cloud |
| **Day 3 (27 Nov)** | Identity, expert auth & RLS DDL remediation | Implement `db.ts` fail-closed fix, `expert_district_assignments` + `APPROVED` check, command-scoped `FOR SELECT`/`FOR UPDATE`, proven `RESTRICTIVE` policy, schema privilege check | Day 2 approvals | Backend + Frontend Dev | PR / local patch (if authorized) | Zero hard-coded URIs; Alembic migration regression clean | Missing implementation authorization | `MODE A` (Local Code) |
| **Day 4 (28 Nov)** | Verifier function, outbox & retention | Implement `verify_regional_signal_provenance()`, compatible writer/recovery serialization + retry reset, source outbox emitters, `acrevia_worker`, `passive_deletes="all"`, `ON DELETE RESTRICT` | Day 3 | Backend Dev | Migration + service updates | `generate_privilege_grants_ddl()` invoked; `< 3` masked; rate-limit keys defined | Incomplete source writer coverage | `MODE A` (Local Code) |
| **Day 5 (29 Nov)** | Offline verification & preflight | Run full offline pytest/AST suite (171+ tests + new unit tests); dry-run Alembic SQL compilation | Day 4 | QA / Security Eng | Offline test report | 100% offline tests pass; 0 secret leaks | Any test failure or secret match | `MODE A` |
| **Day 6 (30 Nov–1 Dec)** | Staging provisioning & live PG verification | Verify Neon branch (`GATE01-PROV-01` resolved), create roles (`GATE-02`), run migration (`GATE-03`), run `verify_staging_rls.py` + concurrency/verifier probes (`GATE-04`) | Day 2 (`GATE-02..04`) + Day 5 | DevOps + Security Eng | Live staging catalog & test logs | All `pg_policies`, `relforcerowsecurity`, `42501`/`23001`/`40001` checks pass | Any `GATE-02..04` unsigned or probe fails | **`MODE B`** |
| **Day 7 (2 Dec)** | Evidence reconciliation & release decision | Reconcile all 15 blockers, 5 residual risks, schedule teardown (`GATE-05`), issue Go/No-Go | Day 6 | Security Lead + Owner | Final release readiness sign-off | Every blocker has attributable closure evidence | Any open blocker $\to$ **NO-GO (`NOT_RELEASED`)** | `MODE A` + `GATE-05` |

*Parallelism:* On Days 3–4, `db.ts` remediation (Frontend) can run in parallel with Backend RLS/Expert/Outbox work. Days 1–2, Day 5, Day 6, and Day 7 are strictly sequential.

---

## 13. RELEASE GATES

| Gate | Current Status (`LOCAL_SOURCE_VERIFIED`) | Required Evidence | Dependency | Authorized Owner | Release Impact |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **GATE-01** | `[x] APPROVED BY OWNER (2026-11-10)` (`staging-rls-phase07`; physical provisioning `LIVE_DATABASE_UNVERIFIED`) | Neon branch metadata resolving `staging-rls-phase07` vs `staging-rls-phase05` (`GATE01-PROV-01`) | Owner branch clarification | Project Owner | Blocks staging target certainty |
| **GATE-02** | `[ ] UNCHECKED (AWAITING SIGN-OFF)` | Signed register + live `pg_roles` check (`acrevia_staging_app`, plus `DB-AUTH-01` roles) | `DB-AUTH-01` | Project Owner | Blocks all staging DB execution |
| **GATE-03** | `[ ] UNCHECKED (AWAITING SIGN-OFF)` | Signed register + Alembic `a1089411c87d` + remediation migration logs + `generate_privilege_grants_ddl()` ACLs | `GATE-02`, Day 3–4 code | Project Owner | Blocks live RLS & verifier DDL |
| **GATE-04** | `[ ] UNCHECKED (AWAITING SIGN-OFF)` | Signed register + `verify_staging_rls.py` + adversarial concurrency/verifier logs | `GATE-03` | Project Owner | Blocks `DB-RLS-01` & `RES-PULSE-READ-01` |
| **GATE-05** | `[ ] UNCHECKED (AWAITING SIGN-OFF)` | Signed register + post-verification branch teardown confirmation | `GATE-04` | Project Owner | Governs staging cleanup |

---

## 14. MODE A / MODE B AUTHORIZATION BOUNDARY

- **Current Mode:** `MODE A ONLY` (read-only analysis and documentation).
- **MODE B (`NOT_AUTHORIZED`):** Requires (1) signed `D-01..03` & `DB-AUTH-01` extension, (2) signed `GATE-02..05`, (3) `GATE01-PROV-01` branch clarification, (4) `DB-CREDENTIAL-EXPOSURE-01` Neon rotation, and (5) explicit implementation authorization for code/migration changes.

---

## 15. FEASIBILITY ASSESSMENT (SEVEN-DAY REALITY CHECK)

**Assessment Outcome:** **`NOT FEASIBLE WITH CURRENT AUTHORIZATION/DEPENDENCIES`**

- **Why:** As of 25 November 2026, `IMPLEMENTATION_STATUS` and `MODE_B_STATUS` are `NOT_AUTHORIZED`, 4 Owner Decisions and 4 Execution Gates (`GATE-02..05`) are unsigned, `DB-CREDENTIAL-EXPOSURE-01` requires external Neon rotation, and substantial backend/DDL/test remediation (proven verifier `RESTRICTIVE` predicate + normalized expert district auth + compatible writer/recovery serialization + outbox + append-only FK/ORM/trigger) has not started.
- **Revised Critical Path:** 2 December 2026 becomes **`CONDITIONALLY FEASIBLE`** *only if* all Owner approvals, Neon secret rotation, and implementation authorization are completed by **26 November 2026 (Day 2)**. Every day of Owner decision delay shifts 2 December 2026 1:1. Security gates must not be weakened to meet the date.

---

## 16. STOP CONDITIONS

1. Any missing Owner signature on Day 2 halts Day 3 implementation and Day 6 Mode B execution.
2. Any live database connection attempt before `GATE-02..04` sign-off is an immediate protocol violation.
3. Any `verify_staging_rls.py` or concurrency/secret-scan failure on Day 6 halts Day 7 release (`NO-GO`).

---

## 17. FINAL DISPOSITION

- **Phase 07 Status:** **`NOT RELEASED`** | **MODE B Status:** **`NOT AUTHORIZED`** | **Implementation:** **`NOT_AUTHORIZED`** | **Live PostgreSQL Verification:** **`NOT_PERFORMED`** | **Blockers Closed:** **`NONE`** | **Owner Decisions Resolved:** **`NONE`** | **Staging Provisioning:** **`UNVERIFIED`**.
- **Owner Decision Request:** Please review and sign `D-01`, `D-02`, `D-03`, `DB-AUTH-01` (extended for `acrevia_verifier` and `acrevia_worker_login`/`acrevia_worker`), `GATE-02` through `GATE-05`, clarify `staging-rls-phase07` vs `staging-rls-phase05` (`GATE01-PROV-01`), rotate the exposed `neondb_owner` credential in Neon, and issue explicit authorization for Day 3–5 implementation.
- **Next Single Authorized Action:** Owner review and sign-off of the pending decisions and gates in `PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md` and `PHASE_07_REGIONAL_PULSE_PROJECT_OWNER_DECISION_RECORD.md`.

---

## 18. EVIDENCE REFERENCES

- **Latest Policy & Concurrency Proofs:** [PHASE_07_TRUSTED_PROVENANCE_VERIFIER_POLICY_COMPOSITION_AND_SERIALIZATION_PROOF.md](file:///c:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_TRUSTED_PROVENANCE_VERIFIER_POLICY_COMPOSITION_AND_SERIALIZATION_PROOF.md), [PHASE_07_TRUSTED_PROVENANCE_FUNCTION_SECURITY_AND_MULTI_TENANT_CONCURRENCY_DESIGN_PROOF.md](file:///c:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_TRUSTED_PROVENANCE_FUNCTION_SECURITY_AND_MULTI_TENANT_CONCURRENCY_DESIGN_PROOF.md), [PHASE_07_TENANT_CONTEXT_VERIFIER_FUNCTION_AND_CREDENTIAL_EXPOSURE_CORRECTIVE_ASSURANCE_REPORT.md](file:///c:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_TENANT_CONTEXT_VERIFIER_FUNCTION_AND_CREDENTIAL_EXPOSURE_CORRECTIVE_ASSURANCE_REPORT.md)
- **Locking, Retention & Source Access:** [PHASE_07_REGIONAL_PULSE_TRUSTED_SOURCE_ACCESS_AND_LOCK_PROTOCOL_CORRECTIVE_ASSURANCE_REPORT.md](file:///c:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_REGIONAL_PULSE_TRUSTED_SOURCE_ACCESS_AND_LOCK_PROTOCOL_CORRECTIVE_ASSURANCE_REPORT.md), [PHASE_07_REGIONAL_PULSE_RECOVERY_LOCKING_PRIVILEGE_AND_EVIDENCE_RETENTION_COMPATIBILITY_AUDIT.md](file:///c:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_REGIONAL_PULSE_RECOVERY_LOCKING_PRIVILEGE_AND_EVIDENCE_RETENTION_COMPATIBILITY_AUDIT.md)
- **Governance & Decisions:** [PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md](file:///c:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_OWNER_AUTHORIZATION_AND_EXECUTION_REGISTER.md), [phase_07_owner_decision_evidence_traceability_matrix.md](file:///c:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/phase_07_owner_decision_evidence_traceability_matrix.md), [PHASE_07_TRUSTED_WRITER_ARCHITECTURE_DECISION_RECORD.md](file:///c:/Users/gokul/OneDrive/Documents/projects/docs/pilot/security/PHASE_07_TRUSTED_WRITER_ARCHITECTURE_DECISION_RECORD.md)
- **Verified Source Files:** [rls.py](file:///c:/Users/gokul/OneDrive/Documents/projects/backend/app/database/rls.py), [dependencies.py](file:///c:/Users/gokul/OneDrive/Documents/projects/backend/app/security/dependencies.py), [regional_pulse.py](file:///c:/Users/gokul/OneDrive/Documents/projects/backend/app/api/v1/endpoints/regional_pulse.py), [regional_pulse_service.py](file:///c:/Users/gokul/OneDrive/Documents/projects/backend/app/services/regional_pulse_service.py), [regional_pulse.py (models)](file:///c:/Users/gokul/OneDrive/Documents/projects/backend/app/models/regional_pulse.py), [expert_profile.py](file:///c:/Users/gokul/OneDrive/Documents/projects/backend/app/models/expert_profile.py), [farm_service.py](file:///c:/Users/gokul/OneDrive/Documents/projects/backend/app/services/farm_service.py), [risk_service.py](file:///c:/Users/gokul/OneDrive/Documents/projects/backend/app/services/riskcast/risk_service.py), [base.py](file:///c:/Users/gokul/OneDrive/Documents/projects/backend/app/database/base.py), [a1089411c87d](file:///c:/Users/gokul/OneDrive/Documents/projects/backend/app/database/migrations/versions/a1089411c87d_enable_postgresql_rls_tenant_isolation.py), [db.ts](file:///c:/Users/gokul/OneDrive/Documents/projects/frontend/lib/server/db.ts)
