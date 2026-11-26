from django.db import migrations

TENANT_TABLES = [
    'hms_branches',
    'hms_departments',
    'hms_audit_logs',
    'hms_hospital_memberships',
    'hms_staff_profiles',
    'hms_patient_profiles',
    'hms_patient_consents',
    'hms_patient_documents',
    'hms_financial_approval_policies',
    'hms_financial_approval_requests',
    'hms_security_audit_events',
    'hms_appointments',
    'hms_emergency_encounters',
    'hms_wards',
    'hms_beds',
    'hms_inpatient_admissions',
    'hms_lab_orders',
    'hms_radiology_orders',
    'hms_diagnostic_reports',
    'hms_medical_documents',
    'hms_invoices',
    'hms_invoice_items',
    'hms_payments',
    'hms_patient_deposits',
    'hms_insurance_claims',
    'hms_chart_of_accounts',
    'hms_journal_entries',
    'hms_medicines',
    'hms_suppliers',
    'hms_prescriptions',
    'hms_dispense_records',
    'hms_purchase_orders',
    'hms_employee_details',
    'hms_payroll_periods',
    'hms_payslips',
    'hms_system_settings',
]


def enable_multitenant_rls(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return  # RLS applies on Supabase PostgreSQL; skipped on local SQLite test DB

    with schema_editor.connection.cursor() as cursor:
        cursor.execute("""
            CREATE OR REPLACE FUNCTION hms_current_hospital_id() RETURNS uuid AS $$
                SELECT NULLIF(current_setting('app.current_hospital_id', true), '')::uuid;
            $$ LANGUAGE sql STABLE;

            CREATE OR REPLACE FUNCTION hms_is_platform_admin() RETURNS boolean AS $$
                SELECT COALESCE(NULLIF(current_setting('app.is_platform_admin', true), '')::boolean, false);
            $$ LANGUAGE sql STABLE;

            CREATE OR REPLACE FUNCTION hms_user_has_hospital_access(target_hospital_id uuid) RETURNS boolean AS $$
                SELECT
                    (hms_current_hospital_id() IS NOT NULL AND target_hospital_id = hms_current_hospital_id())
                    OR (
                        auth.uid() IS NOT NULL AND EXISTS (
                            SELECT 1
                            FROM hms_hospital_memberships m
                            JOIN hms_user_profiles u ON u.id = m.user_profile_id
                            JOIN hms_hospitals h ON h.id = m.hospital_id
                            WHERE u.supabase_user_id = auth.uid()
                              AND m.hospital_id = target_hospital_id
                              AND m.membership_status = 'ACTIVE'
                              AND h.status = 'ACTIVE'
                              AND h.is_active = true
                        )
                    );
            $$ LANGUAGE sql STABLE SECURITY DEFINER;
        """)

        for table in TENANT_TABLES:
            cursor.execute(f"""
                DO $$
                BEGIN
                    IF to_regclass('public.{table}') IS NOT NULL THEN
                        ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
                        DROP POLICY IF EXISTS "tenant_isolation_select_{table}" ON public.{table};
                        DROP POLICY IF EXISTS "tenant_isolation_modify_{table}" ON public.{table};

                        CREATE POLICY "tenant_isolation_select_{table}" ON public.{table}
                            FOR SELECT
                            USING (hms_user_has_hospital_access(hospital_id));

                        CREATE POLICY "tenant_isolation_modify_{table}" ON public.{table}
                            FOR ALL
                            USING (hms_user_has_hospital_access(hospital_id))
                            WITH CHECK (hms_user_has_hospital_access(hospital_id));
                    END IF;
                END $$;
            """)


def disable_multitenant_rls(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    with schema_editor.connection.cursor() as cursor:
        for table in TENANT_TABLES:
            cursor.execute(f"""
                DO $$
                BEGIN
                    IF to_regclass('public.{table}') IS NOT NULL THEN
                        DROP POLICY IF EXISTS "tenant_isolation_select_{table}" ON public.{table};
                        DROP POLICY IF EXISTS "tenant_isolation_modify_{table}" ON public.{table};
                    END IF;
                END $$;
            """)


class Migration(migrations.Migration):

    dependencies = [
        ('saas_platform', '0002_backfill_tenant_and_plans'),
    ]

    operations = [
        migrations.RunPython(enable_multitenant_rls, disable_multitenant_rls),
    ]
