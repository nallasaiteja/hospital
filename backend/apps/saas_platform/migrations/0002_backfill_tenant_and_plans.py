from datetime import timedelta
from decimal import Decimal
from django.db import migrations
from django.utils import timezone


def backfill_first_tenant_and_plans(apps, schema_editor):
    Hospital = apps.get_model('core', 'Hospital')
    Branch = apps.get_model('core', 'Branch')
    Role = apps.get_model('authentication', 'Role')
    UserProfile = apps.get_model('authentication', 'UserProfile')
    HospitalMembership = apps.get_model('authentication', 'HospitalMembership')
    SubscriptionPlan = apps.get_model('saas_platform', 'SubscriptionPlan')
    HospitalSubscription = apps.get_model('saas_platform', 'HospitalSubscription')

    # 1. Ensure PLATFORM_SUPER_ADMIN role exists
    Role.objects.get_or_create(
        name='PLATFORM_SUPER_ADMIN',
        defaults={
            'display_name': 'Platform Super Administrator',
            'description': 'SaaS platform operator managing tenants, onboarding, subscriptions, and platform health.',
        },
    )

    # 2. Seed configurable subscription plan templates (admin-editable pricing)
    plans_spec = [
        {
            'code': 'BASIC',
            'tier': 'BASIC',
            'name': 'Basic Clinic Plan',
            'description': 'Core OPD, Patient Management, Billing, and Basic Reports for single-branch clinics.',
            'billing_cycle': 'MONTHLY',
            'price_amount': Decimal('0.00'),
            'max_branches': 1,
            'max_users': 20,
            'max_beds': 25,
            'storage_limit_gb': 10,
            'enabled_modules': ['DASHBOARD', 'PATIENTS', 'OPD', 'BILLING', 'REPORTS', 'USERS_ROLES', 'SETTINGS_AUDIT', 'PATIENT_PORTAL'],
            'display_order': 1,
        },
        {
            'code': 'PROFESSIONAL',
            'tier': 'PROFESSIONAL',
            'name': 'Professional Hospital Plan',
            'description': 'Full OPD, IPD, Emergency, Pharmacy, Lab, Radiology, Billing, and Multi-Branch support.',
            'billing_cycle': 'MONTHLY',
            'price_amount': Decimal('0.00'),
            'max_branches': 3,
            'max_users': 100,
            'max_beds': 200,
            'storage_limit_gb': 50,
            'enabled_modules': [
                'DASHBOARD', 'PATIENTS', 'OPD', 'EMERGENCY', 'IPD', 'DOCTORS_NURSING',
                'LAB', 'RADIOLOGY', 'PHARMACY', 'INVENTORY', 'OT_ICU', 'BILLING',
                'INSURANCE', 'REPORTS', 'USERS_ROLES', 'SETTINGS_AUDIT', 'PATIENT_PORTAL', 'PRICING_TARIFFS',
            ],
            'display_order': 2,
        },
        {
            'code': 'ENTERPRISE',
            'tier': 'ENTERPRISE',
            'name': 'Enterprise Multi-Branch Plan',
            'description': 'All 28 clinical, financial, treasury, HR, payroll, asset, and BI reporting modules.',
            'billing_cycle': 'ANNUAL',
            'price_amount': Decimal('0.00'),
            'max_branches': 25,
            'max_users': 1000,
            'max_beds': 2500,
            'storage_limit_gb': 500,
            'enabled_modules': ['*'],
            'display_order': 3,
        },
        {
            'code': 'CUSTOM',
            'tier': 'CUSTOM',
            'name': 'Custom Enterprise Plan',
            'description': 'Tailored limits, dedicated SLA, and bespoke module entitlements configured by Platform Admin.',
            'billing_cycle': 'CUSTOM',
            'price_amount': Decimal('0.00'),
            'max_branches': 100,
            'max_users': 5000,
            'max_beds': 10000,
            'storage_limit_gb': 2000,
            'enabled_modules': ['*'],
            'is_public': False,
            'display_order': 4,
        },
    ]

    created_plans = {}
    for spec in plans_spec:
        plan, _ = SubscriptionPlan.objects.get_or_create(code=spec['code'], defaults=spec)
        created_plans[spec['code']] = plan

    # 3. Promote existing Hospital as Tenant #1
    primary_hospital = Hospital.objects.order_by('created_at').first()
    if not primary_hospital:
        return  # Empty DB (e.g. fresh test DB); nothing to backfill

    enterprise_plan = created_plans['ENTERPRISE']
    if not primary_hospital.subscription_plan_id:
        primary_hospital.subscription_plan = enterprise_plan
        primary_hospital.status = 'ACTIVE'
        primary_hospital.onboarding_completed = True
        primary_hospital.save(update_fields=['subscription_plan', 'status', 'onboarding_completed'])

    if not HospitalSubscription.objects.filter(hospital=primary_hospital).exists():
        today = timezone.localdate()
        HospitalSubscription.objects.create(
            hospital=primary_hospital,
            plan=enterprise_plan,
            status='ACTIVE',
            billing_cycle='ANNUAL',
            start_date=today,
            expiry_date=today + timedelta(days=365),
            auto_renew=True,
            notes='Initial Tenant #1 enterprise subscription created during multi-tenant migration.',
        )

    # 4. Create HospitalMembership for every existing UserProfile
    for prof in UserProfile.objects.select_related('role').all():
        if prof.role and prof.role.name == 'PLATFORM_SUPER_ADMIN':
            continue
        staff = getattr(prof, 'staff_profile', None)
        patient = getattr(prof, 'patient_profile', None)
        target_hospital = primary_hospital
        target_branch = None
        target_dept = None
        emp_id = ''

        if staff:
            target_hospital = staff.hospital or primary_hospital
            target_branch = staff.branch
            target_dept = staff.department
            emp_id = staff.employee_id or ''
        elif patient and patient.primary_branch:
            target_hospital = patient.primary_branch.hospital or primary_hospital
            target_branch = patient.primary_branch

        HospitalMembership.objects.get_or_create(
            hospital=target_hospital,
            user_profile=prof,
            defaults={
                'role': prof.role,
                'branch': target_branch,
                'department': target_dept,
                'employee_id': emp_id,
                'membership_status': 'ACTIVE' if prof.is_active else 'SUSPENDED',
                'is_primary': True,
            },
        )

    # 5. Backfill hospital_id across all tenant-owned models
    branch_to_hospital = dict(Branch.objects.values_list('id', 'hospital_id'))
    target_apps = ['core', 'authentication', 'clinical', 'billing_finance', 'pharmacy_inventory', 'operations_hr']

    for app_label in target_apps:
        app_config = apps.get_app_config(app_label)
        for model in app_config.get_models():
            if model._meta.db_table == 'hms_hospitals':
                continue
            field_names = {f.name for f in model._meta.get_fields()}
            if 'hospital' not in field_names:
                continue

            # Backfill from branch FK where available
            if 'branch' in field_names:
                for b_id, h_id in branch_to_hospital.items():
                    model.objects.filter(hospital__isnull=True, branch_id=b_id).update(hospital_id=h_id)
            elif 'primary_branch' in field_names:
                for b_id, h_id in branch_to_hospital.items():
                    model.objects.filter(hospital__isnull=True, primary_branch_id=b_id).update(hospital_id=h_id)

            # Backfill remaining null hospital_id rows to Tenant #1
            model.objects.filter(hospital__isnull=True).update(hospital_id=primary_hospital.id)


def reverse_noop(apps, schema_editor):
    # Non-destructive reverse: preserve existing data and tenant ownership
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('saas_platform', '0001_initial'),
        ('core', '0004_hospital_subscription_plan_and_more'),
        ('authentication', '0006_financialapprovalpolicy_hospital_and_more'),
        ('clinical', '0008_appointment_hospital_bed_hospital_and_more'),
        ('billing_finance', '0012_accountcategory_hospital_accountingperiod_hospital_and_more'),
        ('pharmacy_inventory', '0006_assetmaintenancelog_hospital_and_more'),
        ('operations_hr', '0004_ambulance_hospital_ambulancedispatch_hospital_and_more'),
    ]

    operations = [
        migrations.RunPython(backfill_first_tenant_and_plans, reverse_noop),
    ]
