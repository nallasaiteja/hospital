from decimal import Decimal
from django.db import migrations


def seed_pdf_hmis_pricing_plans(apps, schema_editor):
    SubscriptionPlan = apps.get_model('saas_platform', 'SubscriptionPlan')

    plans = [
        {
            'code': 'HMIS_CLINIC',
            'product_code': 'HMIS',
            'tier': 'BASIC',
            'name': 'Clinic',
            'description': 'Small clinic & outpatient practice — OPD appointments, EMR, prescriptions, and billing.',
            'billing_cycle': 'MONTHLY',
            'price_amount': Decimal('1499.00'),
            'currency': 'INR',
            'max_branches': 1,
            'max_users': 10,
            'max_beds': 10,
            'storage_limit_gb': 5,
            'enabled_modules': ['DASHBOARD', 'PATIENTS', 'OPD', 'BILLING', 'REPORTS'],
            'is_public': True,
            'display_order': 1,
        },
        {
            'code': 'BASIC',
            'product_code': 'HMIS',
            'tier': 'BASIC',
            'name': 'Basic',
            'description': 'Single-facility entry plan — OPD, IPD, Pharmacy, Lab, Billing & Patient Portal.',
            'billing_cycle': 'MONTHLY',
            'price_amount': Decimal('2999.00'),
            'currency': 'INR',
            'max_branches': 1,
            'max_users': 25,
            'max_beds': 50,
            'storage_limit_gb': 15,
            'enabled_modules': ['DASHBOARD', 'PATIENTS', 'OPD', 'IPD', 'PHARMACY', 'LAB', 'BILLING', 'REPORTS'],
            'is_public': True,
            'display_order': 2,
        },
        {
            'code': 'PROFESSIONAL',
            'product_code': 'HMIS',
            'tier': 'PROFESSIONAL',
            'name': 'Professional',
            'description': 'Multiple departments & broader workflows — Full EMR, Radiology, TPA/PM-JAY, HR, Finance & ABDM.',
            'billing_cycle': 'MONTHLY',
            'price_amount': Decimal('5999.00'),
            'currency': 'INR',
            'max_branches': 5,
            'max_users': 150,
            'max_beds': 250,
            'storage_limit_gb': 50,
            'enabled_modules': ['*'],
            'is_public': True,
            'display_order': 3,
        },
        {
            'code': 'ENTERPRISE',
            'product_code': 'HMIS',
            'tier': 'ENTERPRISE',
            'name': 'Enterprise',
            'description': 'Multiple facilities, custom integrations, dedicated support commitments & unlimited modules.',
            'billing_cycle': 'CUSTOM',
            'price_amount': Decimal('0.00'),
            'currency': 'INR',
            'max_branches': 50,
            'max_users': 1000,
            'max_beds': 2000,
            'storage_limit_gb': 500,
            'enabled_modules': ['*'],
            'is_public': True,
            'display_order': 4,
        },
    ]

    for p in plans:
        code = p.pop('code')
        SubscriptionPlan.objects.update_or_create(code=code, defaults=p)


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ('saas_platform', '0005_hospitalsubscription_grace_period_days_and_more'),
    ]

    operations = [
        migrations.RunPython(seed_pdf_hmis_pricing_plans, noop_reverse),
    ]
