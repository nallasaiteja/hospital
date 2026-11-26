import uuid
from django.db import models


class BaseUUIDModel(models.Model):
    """
    Abstract base model providing UUID primary keys and standard audit timestamps.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    is_active = models.BooleanField(default=True)

    class Meta:
        abstract = True


class HospitalType(models.TextChoices):
    MULTI_SPECIALTY = 'MULTI_SPECIALTY', 'Multi-Specialty Hospital'
    SUPER_SPECIALTY = 'SUPER_SPECIALTY', 'Super-Specialty Hospital'
    CLINIC = 'CLINIC', 'Outpatient Clinic / Polyclinic'
    DIAGNOSTIC_CENTER = 'DIAGNOSTIC_CENTER', 'Diagnostic & Imaging Center'
    NURSING_HOME = 'NURSING_HOME', 'Nursing Home / Maternity'
    TEACHING_HOSPITAL = 'TEACHING_HOSPITAL', 'Medical College & Teaching Hospital'


class HospitalStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending Approval'
    ACTIVE = 'ACTIVE', 'Active'
    SUSPENDED = 'SUSPENDED', 'Suspended'
    INACTIVE = 'INACTIVE', 'Inactive'


class Hospital(BaseUUIDModel):
    """
    Represents an independent healthcare organization / SaaS Tenant.
    """
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=50, unique=True, db_index=True)
    legal_name = models.CharField(max_length=255, blank=True)
    hospital_type = models.CharField(
        max_length=30,
        choices=HospitalType.choices,
        default=HospitalType.MULTI_SPECIALTY,
        db_index=True,
    )
    tax_identifier = models.CharField(max_length=100, blank=True, help_text="GSTIN / PAN / Corporate Tax ID")
    registration_number = models.CharField(max_length=100, blank=True, db_index=True)
    contact_email = models.EmailField(blank=True)
    contact_phone = models.CharField(max_length=30, blank=True)
    website = models.URLField(blank=True)
    logo_url = models.URLField(max_length=500, blank=True)
    address_line1 = models.CharField(max_length=255)
    address_line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20)
    country = models.CharField(max_length=100, default='India')
    currency = models.CharField(max_length=10, default='INR')
    timezone = models.CharField(max_length=50, default='Asia/Kolkata')
    status = models.CharField(
        max_length=20,
        choices=HospitalStatus.choices,
        default=HospitalStatus.ACTIVE,
        db_index=True,
    )
    subscription_plan = models.ForeignKey(
        'saas_platform.SubscriptionPlan',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='hospitals',
    )
    bed_capacity = models.PositiveIntegerField(default=100)
    branch_limit = models.PositiveIntegerField(default=5)
    onboarding_completed = models.BooleanField(default=True)
    settings_json = models.JSONField(
        default=dict,
        blank=True,
        help_text="Tenant-specific operational settings (branding, working hours, notifications, tax, OPD/IPD defaults)"
    )

    class Meta:
        db_table = 'hms_hospitals'
        verbose_name = 'Hospital'
        verbose_name_plural = 'Hospitals'

    def __str__(self):
        return f"{self.name} ({self.code})"


class Branch(BaseUUIDModel):
    """
    Individual operational hospital facility, hospital branch, or clinic.
    """
    hospital = models.ForeignKey(Hospital, on_delete=models.PROTECT, related_name='branches')
    name = models.CharField(max_length=255)
    code = models.CharField(max_length=50, unique=True, db_index=True)
    is_main_branch = models.BooleanField(default=False)
    phone = models.CharField(max_length=30, blank=True)
    email = models.EmailField(blank=True)
    address_line1 = models.CharField(max_length=255)
    address_line2 = models.CharField(max_length=255, blank=True)
    city = models.CharField(max_length=100)
    state = models.CharField(max_length=100)
    postal_code = models.CharField(max_length=20)
    country = models.CharField(max_length=100, default='India')
    operating_hours = models.JSONField(default=dict, blank=True)

    class Meta:
        db_table = 'hms_branches'
        verbose_name = 'Branch'
        verbose_name_plural = 'Branches'
        ordering = ['name']

    def __str__(self):
        return f"{self.name} - {self.hospital.code}"


class Department(BaseUUIDModel):
    """
    Specialty medical or administrative departments within a specific hospital branch.
    """
    hospital = models.ForeignKey(Hospital, on_delete=models.PROTECT, null=True, blank=True, related_name='departments')
    branch = models.ForeignKey(Branch, on_delete=models.CASCADE, related_name='departments')
    name = models.CharField(max_length=150)
    code = models.CharField(max_length=50)
    description = models.TextField(blank=True)
    head_of_department_id = models.UUIDField(null=True, blank=True, help_text="StaffProfile UUID")

    class Meta:
        db_table = 'hms_departments'
        verbose_name = 'Department'
        verbose_name_plural = 'Departments'
        unique_together = ('branch', 'code')
        ordering = ['name']

    def save(self, *args, **kwargs):
        if not self.hospital_id and self.branch_id:
            self.hospital_id = self.branch.hospital_id
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.name} ({self.branch.name})"


class AuditLog(models.Model):
    """
    Immutable audit trail recording critical actions, clinical modifications, and security events.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey(Hospital, on_delete=models.SET_NULL, null=True, blank=True, related_name='audit_logs')
    actor_user_id = models.UUIDField(null=True, blank=True, db_index=True, help_text="Supabase auth UUID")
    actor_email = models.CharField(max_length=255, blank=True)
    action = models.CharField(max_length=100, db_index=True)
    entity_type = models.CharField(max_length=100, db_index=True)
    entity_id = models.CharField(max_length=100, blank=True)
    branch = models.ForeignKey(Branch, on_delete=models.SET_NULL, null=True, blank=True, related_name='audit_logs')
    ip_address = models.GenericIPAddressField(null=True, blank=True)
    user_agent = models.TextField(blank=True)
    old_values = models.JSONField(null=True, blank=True)
    new_values = models.JSONField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'hms_audit_logs'
        verbose_name = 'Audit Log'
        verbose_name_plural = 'Audit Logs'
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if not self.hospital_id and self.branch_id:
            self.hospital_id = self.branch.hospital_id
        super().save(*args, **kwargs)

    def __str__(self):
        return f"[{self.created_at}] {self.actor_email or 'System'} -> {self.action} on {self.entity_type} {self.entity_id}"

    def delete(self, *args, **kwargs):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("Audit logs are immutable and cannot be deleted.")
