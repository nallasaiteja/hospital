# AURA HMS — Multi-Tenant SaaS Architecture & Deployment Guide

## 1. Multi-Tenant Architecture Overview
AURA HMS operates as a **shared-application, strictly isolated multi-tenant SaaS platform** on the preserved stack (`React + TypeScript`, `Django REST Framework`, `Supabase PostgreSQL`, `Render`).

- **Tenant Entity:** `core.Hospital` (`hms_hospitals`) represents each independent hospital organization.
- **Multi-Branch Sub-Hierarchy:** `core.Branch` (`hms_branches`) and `core.Department` (`hms_departments`) belong to a `Hospital` tenant. Multiple branches of one organization share consolidated organization reporting while staying completely isolated from other hospital tenants.
- **Multi-Hospital Identity:** One `UserProfile` (`hms_user_profiles`) can belong to multiple hospitals via `HospitalMembership` (`hms_hospital_memberships`), with independent roles, branches, departments, and employee IDs per hospital.
- **Platform Operator Role:** `PLATFORM_SUPER_ADMIN` manages tenants, registration approvals, subscription plans, and platform health via `/api/v1/platform/`, and is explicitly blocked from unrestricted access to hospital clinical/patient EMR endpoints.

---

## 2. Defense-in-Depth Tenant Isolation

1. **Request Context & Header Validation (`apps/core/tenant_middleware.py`):**
   - Frontend sends `X-Hospital-ID` automatically from `localStorage`.
   - Backend **never trusts** `X-Hospital-ID` blindly; `resolve_active_tenant_for_request()` verifies an `ACTIVE` `HospitalMembership` and checks `Hospital.status == 'ACTIVE'`.
   - Suspended or inactive hospitals are immediately blocked with `HTTP 403 Forbidden`.
2. **Global DRF Guard (`TenantIsolationPermission`):**
   - Registered in `REST_FRAMEWORK['DEFAULT_PERMISSION_CLASSES']`.
   - Enforces tenant membership, suspended-hospital blocking, Platform Super Admin clinical data protection, subscription module entitlements, and object-level `obj.hospital_id == request.active_hospital_id`.
3. **QuerySet Filtering (`apps/core/tenant_queryset.py`):**
   - `filter_queryset_by_tenant()` and `validate_branch_belongs_to_tenant()` prevent cross-tenant listing and cross-tenant `branch_id` parameter tampering.
4. **Automatic Tenant Stamping (`apps/core/tenant_signals.py`):**
   - `pre_save` signal automatically stamps `hospital_id` across all 170+ tenant-owned models from parent FKs or active `tenant_context`.
5. **PostgreSQL Row-Level Security (`apps/saas_platform/migrations/0003_enable_multitenant_rls.py`):**
   - Enables RLS policies on tenant tables using `hms_user_has_hospital_access(hospital_id)` backed by `SET LOCAL app.current_hospital_id` and `auth.uid()` membership verification.
   - **Production Requirement:** Configure `DATABASE_URL` on Render to connect using a dedicated non-superuser PostgreSQL role (`hms_app_user` with `NOBYPASSRLS`) for runtime requests, and reserve `DIRECT_URL` (migration role) for `python manage.py migrate` during `./build.sh`.

---

## 3. Staged Migration & Rollback Runbook (Supabase Production)

1. **Backup First:** Take a full Supabase PostgreSQL snapshot (`pg_dump` or Supabase Point-in-Time Recovery checkpoint).
2. **Apply Schema & Backfill Migrations:**
   ```bash
   python manage.py migrate
   ```
   - Adds nullable `hospital_id` columns across all tenant-owned tables (`core`, `authentication`, `clinical`, `billing_finance`, `pharmacy_inventory`, `operations_hr`).
   - Creates `hms_subscription_plans`, `hms_hospital_subscriptions`, `hms_subscription_payments`, `hms_hospital_registrations`, `hms_platform_audit_logs`, and `hms_hospital_memberships`.
   - `0002_backfill_tenant_and_plans` idempotently seeds the 4 configurable plans (`BASIC`, `PROFESSIONAL`, `ENTERPRISE`, `CUSTOM`), promotes the existing hospital to Tenant #1 (`ACTIVE`, `ENTERPRISE`), creates `HospitalMembership` rows for all existing users, and backfills `hospital_id` on all existing rows.
   - `0003_enable_multitenant_rls` activates PostgreSQL RLS policies.
3. **Rollback:** Every migration is reversible (`migrate <app> <previous_migration>`), and `0002_backfill_tenant_and_plans` is non-destructive.

---

## 4. Key SaaS Endpoints & Frontend Routes

| Capability | Backend API | Frontend Route |
|---|---|---|
| Hospital Registration | `POST /api/v1/platform/register-hospital/` | `/register-hospital` |
| Multi-Hospital Selection & Switching | `GET /api/v1/auth/me/`, `POST /api/v1/auth/switch-hospital/` | `/select-hospital` & Header Switcher |
| Platform Super Admin Console | `/api/v1/platform/dashboard/`, `/hospitals/`, `/registrations/`, `/plans/`, `/subscriptions/`, `/audit-logs/` | `/platform-admin` |
| Tenant Settings & Onboarding | `GET/PATCH /api/v1/platform/tenant/settings/` | `/staff/hospital-settings` |
