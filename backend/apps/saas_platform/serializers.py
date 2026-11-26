from rest_framework import serializers
from apps.core.models import Hospital, Branch, Department
from apps.saas_platform.models import (
    SubscriptionPlan,
    HospitalSubscription,
    SubscriptionPaymentRecord,
    HospitalRegistrationRequest,
    PlatformAuditLog,
    DemoRequest,
)


class SubscriptionPlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = SubscriptionPlan
        fields = [
            'id', 'code', 'tier', 'name', 'description', 'billing_cycle',
            'price_amount', 'currency', 'max_branches', 'max_users',
            'max_beds', 'storage_limit_gb', 'enabled_modules',
            'is_public', 'is_active', 'display_order', 'created_at', 'updated_at',
        ]


class HospitalSubscriptionSerializer(serializers.ModelSerializer):
    plan_name = serializers.CharField(source='plan.name', read_only=True)
    plan_code = serializers.CharField(source='plan.code', read_only=True)
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)
    effective_price = serializers.DecimalField(max_digits=12, decimal_places=2, read_only=True)
    effective_modules = serializers.ListField(read_only=True)

    class Meta:
        model = HospitalSubscription
        fields = [
            'id', 'hospital', 'hospital_name', 'plan', 'plan_name', 'plan_code',
            'status', 'billing_cycle', 'price_override', 'effective_price',
            'start_date', 'expiry_date', 'auto_renew', 'custom_limits',
            'custom_enabled_modules', 'effective_modules', 'notes', 'created_at',
        ]


class SubscriptionPaymentRecordSerializer(serializers.ModelSerializer):
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)

    class Meta:
        model = SubscriptionPaymentRecord
        fields = [
            'id', 'subscription', 'hospital', 'hospital_name', 'invoice_reference',
            'amount', 'currency', 'payment_status', 'payment_mode',
            'billing_period_start', 'billing_period_end', 'paid_at',
            'transaction_reference', 'notes', 'created_at',
        ]


class HospitalTenantSerializer(serializers.ModelSerializer):
    subscription_plan_name = serializers.CharField(source='subscription_plan.name', read_only=True, default=None)
    subscription_plan_code = serializers.CharField(source='subscription_plan.code', read_only=True, default=None)
    branch_count = serializers.IntegerField(source='branches.count', read_only=True)
    member_count = serializers.IntegerField(source='memberships.count', read_only=True)

    class Meta:
        model = Hospital
        fields = [
            'id', 'name', 'code', 'legal_name', 'hospital_type', 'tax_identifier',
            'registration_number', 'contact_email', 'contact_phone', 'website',
            'logo_url', 'address_line1', 'address_line2', 'city', 'state',
            'postal_code', 'country', 'currency', 'timezone', 'status',
            'subscription_plan', 'subscription_plan_name', 'subscription_plan_code',
            'bed_capacity', 'branch_limit', 'onboarding_completed', 'settings_json',
            'branch_count', 'member_count', 'is_active', 'created_at', 'updated_at',
        ]


class HospitalRegistrationRequestSerializer(serializers.ModelSerializer):
    requested_plan_name = serializers.CharField(source='requested_plan.name', read_only=True, default=None)

    class Meta:
        model = HospitalRegistrationRequest
        fields = [
            'id', 'hospital_name', 'registration_number', 'hospital_type',
            'contact_person', 'email', 'phone', 'address', 'city', 'state', 'country',
            'number_of_beds', 'number_of_branches', 'required_modules',
            'requested_plan', 'requested_plan_name', 'status',
            'reviewed_by_email', 'reviewed_at', 'review_notes',
            'provisioned_hospital', 'created_at',
        ]
        read_only_fields = ['id', 'status', 'reviewed_by_email', 'reviewed_at', 'review_notes', 'provisioned_hospital', 'created_at']


class PlatformAuditLogSerializer(serializers.ModelSerializer):
    target_hospital_name = serializers.CharField(source='target_hospital.name', read_only=True, default=None)

    class Meta:
        model = PlatformAuditLog
        fields = [
            'id', 'actor_user_id', 'actor_email', 'action',
            'target_hospital', 'target_hospital_name', 'entity_type',
            'entity_id', 'ip_address', 'details', 'created_at',
        ]


class DemoRequestSerializer(serializers.ModelSerializer):
    class Meta:
        model = DemoRequest
        fields = [
            'id', 'full_name', 'work_email', 'phone',
            'hospital_name', 'hospital_type', 'bed_capacity', 'city',
            'preferred_date', 'message', 'status',
            'admin_notes', 'handled_by_email', 'handled_at', 'created_at',
        ]
        read_only_fields = ['id', 'handled_by_email', 'handled_at', 'created_at']
