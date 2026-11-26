from django.db import migrations

ABDM_TABLES = [
    'hms_abdm_configs',
    'hms_patient_abha_mappings',
    'hms_abdm_consent_records',
    'hms_abdm_record_exchanges',
    'hms_abdm_audit_logs',
]


def enable_abdm_rls(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    with schema_editor.connection.cursor() as cursor:
        for table in ABDM_TABLES:
            cursor.execute(f"""
                DO $$
                BEGIN
                    IF to_regclass('public.{table}') IS NOT NULL THEN
                        ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY;
                        DROP POLICY IF EXISTS "tenant_isolation_select_{table}" ON public.{table};
                        DROP POLICY IF EXISTS "tenant_isolation_modify_{table}" ON public.{table};
                        CREATE POLICY "tenant_isolation_select_{table}" ON public.{table}
                            FOR SELECT USING (hms_user_has_hospital_access(hospital_id));
                        CREATE POLICY "tenant_isolation_modify_{table}" ON public.{table}
                            FOR ALL USING (hms_user_has_hospital_access(hospital_id))
                            WITH CHECK (hms_user_has_hospital_access(hospital_id));
                    END IF;
                END $$;
            """)


def disable_abdm_rls(apps, schema_editor):
    if schema_editor.connection.vendor != 'postgresql':
        return
    with schema_editor.connection.cursor() as cursor:
        for table in ABDM_TABLES:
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
        ('abdm', '0001_initial'),
        ('saas_platform', '0003_enable_multitenant_rls'),
    ]

    operations = [
        migrations.RunPython(enable_abdm_rls, disable_abdm_rls),
    ]
