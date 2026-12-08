import uuid
from decimal import Decimal
from django.db import models
from django.utils import timezone
from apps.core.models import BaseUUIDModel, Hospital


class PlanTier(models.TextChoices):
    BASIC = 'BASIC', 'Basic'
    PROFESSIONAL = 'PROFESSIONAL', 'Professional'
    ENTERPRISE = 'ENTERPRISE', 'Enterprise'
    CUSTOM = 'CUSTOM', 'Custom Enterprise'


class BillingCycle(models.TextChoices):
    MONTHLY = 'MONTHLY', 'Monthly'
    QUARTERLY = 'QUARTERLY', 'Quarterly'
    ANNUAL = 'ANNUAL', 'Annual'
    CUSTOM = 'CUSTOM', 'Custom'


class SubscriptionStatus(models.TextChoices):
    TRIAL = 'TRIAL', 'Trial'
    ACTIVE = 'ACTIVE', 'Active'
    PAST_DUE = 'PAST_DUE', 'Past Due'
    EXPIRED = 'EXPIRED', 'Expired'
    SUSPENDED = 'SUSPENDED', 'Suspended'
    CANCELLED = 'CANCELLED', 'Cancelled'


class RegistrationStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending Review'
    APPROVED = 'APPROVED', 'Approved'
    REJECTED = 'REJECTED', 'Rejected'


class SubscriptionPlan(BaseUUIDModel):
    """
    Configurable SaaS subscription plans managed by the Platform Super Admin.
    Pricing and module entitlements are stored in DB (never hardcoded).
    """
    code = models.CharField(max_length=50, unique=True, db_index=True)
    product_code = models.CharField(max_length=30, default='HMIS', db_index=True, help_text="Product identifier (e.g. HMIS)")
    tier = models.CharField(max_length=25, choices=PlanTier.choices, default=PlanTier.BASIC)
    name = models.CharField(max_length=120)
    description = models.TextField(blank=True)
    billing_cycle = models.CharField(max_length=20, choices=BillingCycle.choices, default=BillingCycle.MONTHLY)
    price_amount = models.DecimalField(max_digits=12, decimal_places=2, default=Decimal('0.00'))
    currency = models.CharField(max_length=10, default='INR')
    max_branches = models.PositiveIntegerField(default=1)
    max_users = models.PositiveIntegerField(default=25)
    max_beds = models.PositiveIntegerField(default=50)
    storage_limit_gb = models.PositiveIntegerField(default=10)
    enabled_modules = models.JSONField(
        default=list,
        blank=True,
        help_text="List of enabled RBAC module codes (e.g. ['OPD', 'IPD', 'PHARMACY', 'LAB', 'BILLING'])"
    )
    is_public = models.BooleanField(default=True)
    display_order = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = 'hms_subscription_plans'
        ordering = ['display_order', 'name']

    def __str__(self):
        return f"{self.name} ({self.code})"


class HospitalSubscription(BaseUUIDModel):
    """
    Active or historical SaaS subscription binding a Hospital tenant to a SubscriptionPlan.
    """
    hospital = models.ForeignKey(Hospital, on_delete=models.CASCADE, related_name='subscriptions')
    plan = models.ForeignKey(SubscriptionPlan, on_delete=models.PROTECT, related_name='hospital_subscriptions')
    status = models.CharField(max_length=20, choices=SubscriptionStatus.choices, default=SubscriptionStatus.TRIAL, db_index=True)
    billing_cycle = models.CharField(max_length=20, choices=BillingCycle.choices, default=BillingCycle.MONTHLY)
    price_override = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True)
    start_date = models.DateField(default=timezone.localdate)
    expiry_date = models.DateField(db_index=True)
    grace_period_days = models.PositiveIntegerField(default=7, help_text="Days after expiry_date before hard suspension")
    auto_renew = models.BooleanField(default=True)
    custom_limits = models.JSONField(default=dict, blank=True)
    custom_enabled_modules = models.JSONField(default=list, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        db_table = 'hms_hospital_subscriptions'
        ordering = ['-start_date', '-created_at']

    @property
    def effective_price(self):
        return self.price_override if self.price_override is not None else self.plan.price_amount

    @property
    def effective_modules(self):
        if self.custom_enabled_modules:
            return self.custom_enabled_modules
        return self.plan.enabled_modules or []

    def is_module_enabled(self, module_code: str) -> bool:
        modules = self.effective_modules
        if not modules or '*' in modules:
            return True
        return module_code.upper() in [m.upper() for m in modules]

    def __str__(self):
        return f"{self.hospital.code} -> {self.plan.name} [{self.status}]"


class SubscriptionPaymentRecord(BaseUUIDModel):
    """
    SaaS subscription billing & payment history.
    Strictly separated from hospital patient billing (hms_invoices / hms_payments).
    Live payment gateways remain disabled unless explicitly configured.
    """
    subscription = models.ForeignKey(HospitalSubscription, on_delete=models.CASCADE, related_name='payment_records')
    hospital = models.ForeignKey(Hospital, on_delete=models.CASCADE, related_name='subscription_payments')
    invoice_reference = models.CharField(max_length=60, unique=True, db_index=True)
    amount = models.DecimalField(max_digits=12, decimal_places=2)
    currency = models.CharField(max_length=10, default='INR')
    payment_status = models.CharField(
        max_length=20,
        choices=[('PENDING', 'Pending'), ('PAID', 'Paid'), ('FAILED', 'Failed'), ('REFUNDED', 'Refunded')],
        default='PENDING',
        db_index=True,
    )
    payment_mode = models.CharField(max_length=30, default='MANUAL_INVOICE')
    billing_period_start = models.DateField()
    billing_period_end = models.DateField()
    paid_at = models.DateTimeField(null=True, blank=True)
    transaction_reference = models.CharField(max_length=120, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        db_table = 'hms_subscription_payments'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.invoice_reference} ({self.hospital.code}) - {self.payment_status}"


class HospitalRegistrationRequest(BaseUUIDModel):
    """
    Self-service hospital registration & SaaS onboarding application.
    Reviewed and approved/rejected by the Platform Super Admin.
    """
    hospital_name = models.CharField(max_length=255)
    registration_number = models.CharField(max_length=100, db_index=True)
    hospital_type = models.CharField(max_length=40, default='MULTI_SPECIALTY')
    contact_person = models.CharField(max_length=150)
    email = models.EmailField(db_index=True)
    phone = models.CharField(max_length=30)
    address = models.TextField()
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    country = models.CharField(max_length=100, default='India')
    number_of_beds = models.PositiveIntegerField(default=50)
    number_of_branches = models.PositiveIntegerField(default=1)
    required_modules = models.JSONField(default=list, blank=True)
    requested_plan = models.ForeignKey(SubscriptionPlan, on_delete=models.SET_NULL, null=True, blank=True)

    status = models.CharField(max_length=20, choices=RegistrationStatus.choices, default=RegistrationStatus.PENDING, db_index=True)
    reviewed_by_email = models.EmailField(blank=True)
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_notes = models.TextField(blank=True)
    provisioned_hospital = models.ForeignKey(Hospital, on_delete=models.SET_NULL, null=True, blank=True, related_name='registration_requests')

    class Meta:
        db_table = 'hms_hospital_registrations'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.hospital_name} ({self.registration_number}) [{self.status}]"


class PlatformAuditLog(models.Model):
    """
    Immutable SaaS-level platform audit trail (tenant lifecycle, subscriptions, security events).
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    actor_user_id = models.UUIDField(null=True, blank=True, db_index=True)
    actor_email = models.CharField(max_length=255, db_index=True)
    action = models.CharField(max_length=100, db_index=True)
    target_hospital = models.ForeignKey(Hospital, on_delete=models.SET_NULL, null=True, blank=True, related_name='platform_audit_logs')
    entity_type = models.CharField(max_length=80, db_index=True)
    entity_id = models.CharField(max_length=100, blank=True)
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'hms_platform_audit_logs'
        ordering = ['-created_at']

    def delete(self, *args, **kwargs):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Platform audit logs are immutable and cannot be deleted.")

    def __str__(self):
        return f"[{self.created_at}] {self.actor_email} -> {self.action} ({self.entity_type})"


class DemoRequestStatus(models.TextChoices):
    NEW = 'NEW', 'New'
    CONTACTED = 'CONTACTED', 'Contacted'
    DEMO_SCHEDULED = 'DEMO_SCHEDULED', 'Demo Scheduled'
    CONVERTED = 'CONVERTED', 'Converted to Customer'
    CLOSED = 'CLOSED', 'Closed'


class DemoRequest(BaseUUIDModel):
    """
    Inbound B2B SaaS Demo Request submitted from the Merugu public website.
    Reviewed and managed by Super Admins / Platform Super Admins.
    """
    full_name = models.CharField(max_length=150)
    work_email = models.EmailField(db_index=True)
    phone = models.CharField(max_length=30)
    hospital_name = models.CharField(max_length=255)
    hospital_type = models.CharField(max_length=50, default='MULTI_SPECIALTY', blank=True)
    bed_capacity = models.CharField(max_length=50, blank=True, default='')
    city = models.CharField(max_length=120, blank=True, default='')
    preferred_date = models.DateField(null=True, blank=True)
    message = models.TextField(blank=True, default='')
    status = models.CharField(
        max_length=25,
        choices=DemoRequestStatus.choices,
        default=DemoRequestStatus.NEW,
        db_index=True,
    )
    admin_notes = models.TextField(blank=True, default='')
    handled_by_email = models.CharField(max_length=255, blank=True, default='')
    handled_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'hms_demo_requests'
        verbose_name = 'Demo Request'
        verbose_name_plural = 'Demo Requests'
        ordering = ['-created_at']

    def __str__(self):
        return f"{self.hospital_name} - {self.full_name} ({self.status})"
