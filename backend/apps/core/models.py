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


class ComplaintCategory(models.TextChoices):
    DOCTOR_CLINICAL = 'DOCTOR_CLINICAL', 'Doctor / Clinical Care'
    NURSING_CARE = 'NURSING_CARE', 'Nursing & Ward Care'
    RECEPTION_FRONT_DESK = 'RECEPTION_FRONT_DESK', 'Reception & Front Desk'
    BILLING_OVERCHARGE = 'BILLING_OVERCHARGE', 'Billing & Overcharging'
    PHARMACY = 'PHARMACY', 'Pharmacy & Medications'
    LAB_DIAGNOSTICS = 'LAB_DIAGNOSTICS', 'Laboratory & Radiology'
    FACILITY_CLEANLINESS = 'FACILITY_CLEANLINESS', 'Facility & Cleanliness'
    STAFF_BEHAVIOR = 'STAFF_BEHAVIOR', 'Staff Conduct & Behavior'
    OTHER = 'OTHER', 'Other Grievance'


class ComplaintSeverity(models.TextChoices):
    LOW = 'LOW', 'Low'
    MEDIUM = 'MEDIUM', 'Medium'
    HIGH = 'HIGH', 'High'
    CRITICAL = 'CRITICAL', 'Critical'


class ComplaintStatus(models.TextChoices):
    OPEN = 'OPEN', 'Open'
    UNDER_REVIEW = 'UNDER_REVIEW', 'Under Review'
    ESCALATED = 'ESCALATED', 'Escalated'
    RESOLVED = 'RESOLVED', 'Resolved'
    CLOSED = 'CLOSED', 'Closed'


class PatientComplaint(BaseUUIDModel):
    """
    Patient Complaint & Upward Hierarchy Escalation record.
    Automatically routes complaints to superior management roles strictly within
    the same hospital while hiding the complaint from the accused staff member.
    """
    complaint_number = models.CharField(max_length=50, unique=True, db_index=True)
    hospital = models.ForeignKey(Hospital, on_delete=models.PROTECT, related_name='patient_complaints')
    branch = models.ForeignKey(Branch, on_delete=models.SET_NULL, null=True, blank=True, related_name='patient_complaints')
    department = models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, blank=True, related_name='patient_complaints')
    patient = models.ForeignKey(
        'authentication.PatientProfile',
        on_delete=models.CASCADE,
        related_name='complaints',
    )
    category = models.CharField(max_length=35, choices=ComplaintCategory.choices, default=ComplaintCategory.OTHER)
    against_staff = models.ForeignKey(
        'authentication.StaffProfile',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='complaints_against',
    )
    against_staff_name = models.CharField(max_length=150, blank=True)
    against_role = models.CharField(max_length=50, blank=True)
    subject = models.CharField(max_length=200)
    description = models.TextField()
    severity = models.CharField(max_length=20, choices=ComplaintSeverity.choices, default=ComplaintSeverity.MEDIUM)
    is_anonymous = models.BooleanField(default=False)
    routed_to_roles = models.JSONField(default=list, blank=True)
    escalation_level = models.PositiveSmallIntegerField(default=1)  # 1=Dept/Branch/HR, 2=Hospital Admin, 3=Super Admin
    status = models.CharField(max_length=20, choices=ComplaintStatus.choices, default=ComplaintStatus.OPEN, db_index=True)
    resolution_notes = models.TextField(blank=True)
    internal_remarks = models.TextField(blank=True)
    handled_by = models.ForeignKey(
        'authentication.UserProfile',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='handled_complaints',
    )
    resolved_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'hms_patient_complaints'
        verbose_name = 'Patient Complaint'
        verbose_name_plural = 'Patient Complaints'
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.complaint_number}] {self.subject} ({self.status})"


class ClinicalFormTemplate(BaseUUIDModel):
    """
    NABH AAC.1a / AAC.5b: Configurable templates for Patient Registration, Admission,
    Discharge Summary, Progress Notes, and Consent Forms with mandatory/optional field flags.
    """
    hospital = models.ForeignKey(Hospital, on_delete=models.PROTECT, null=True, blank=True, related_name='clinical_templates')
    template_type = models.CharField(
        max_length=40,
        db_index=True,
        help_text="PATIENT_REGISTRATION, ADMISSION_FORM, DISCHARGE_SUMMARY, PROGRESS_NOTE, CONSENT_FORM"
    )
    name = models.CharField(max_length=150)
    description = models.TextField(blank=True)
    fields_config = models.JSONField(
        default=list,
        blank=True,
        help_text="List of {key, label, field_type, mandatory, editable, options}"
    )
    is_active = models.BooleanField(default=True)
    is_default = models.BooleanField(default=False)
    updated_by_email = models.EmailField(blank=True)

    class Meta:
        db_table = 'hms_clinical_form_templates'
        ordering = ['template_type', 'name']

    def __str__(self):
        return f"[{self.template_type}] {self.name}"


class HospitalSecurityPolicy(BaseUUIDModel):
    """
    NABH DOM.4a / DOM.4b / DOM.4c: Configurable Password Policy, Auto Screen Lock,
    and Failed-Login User Account Lockout settings per hospital.
    """
    hospital = models.OneToOneField(Hospital, on_delete=models.CASCADE, related_name='security_policy')
    min_password_length = models.PositiveSmallIntegerField(default=8)
    require_uppercase = models.BooleanField(default=True)
    require_number = models.BooleanField(default=True)
    require_special_char = models.BooleanField(default=True)
    password_expiry_days = models.PositiveSmallIntegerField(default=90)
    auto_screen_lock_enabled = models.BooleanField(default=True)
    auto_screen_lock_minutes = models.PositiveSmallIntegerField(default=15)
    lockout_enabled = models.BooleanField(default=True)
    max_failed_login_attempts = models.PositiveSmallIntegerField(default=5)
    lockout_duration_minutes = models.PositiveSmallIntegerField(default=30)
    updated_by_email = models.EmailField(blank=True)

    class Meta:
        db_table = 'hms_hospital_security_policies'

    def __str__(self):
        return f"SecurityPolicy({self.hospital.name})"


class LoginAttemptTracker(BaseUUIDModel):
    """
    NABH DOM.4c: Tracks failed login attempts per email/account and enforces timed lockouts.
    """
    email = models.EmailField(unique=True, db_index=True)
    failed_attempts = models.PositiveSmallIntegerField(default=0)
    last_failed_at = models.DateTimeField(null=True, blank=True)
    locked_until = models.DateTimeField(null=True, blank=True)
    last_ip = models.GenericIPAddressField(null=True, blank=True)

    class Meta:
        db_table = 'hms_login_attempt_trackers'

    def __str__(self):
        return f"LoginAttempt({self.email}, fails={self.failed_attempts})"
