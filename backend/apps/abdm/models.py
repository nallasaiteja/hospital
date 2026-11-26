import uuid
from django.db import models
from django.utils import timezone
from apps.core.models import BaseUUIDModel, Hospital
from apps.authentication.models import PatientProfile
from apps.abdm.crypto import encrypt_sensitive, decrypt_sensitive, hash_abha_number, mask_abha_number, scrub_audit_details


class ABDMEnvironment(models.TextChoices):
    SANDBOX = 'SANDBOX', 'ABDM Sandbox (sbx)'
    PRODUCTION = 'PRODUCTION', 'ABDM Production (abdm)'


class ABDMIntegrationStatus(models.TextChoices):
    NOT_CONFIGURED = 'NOT_CONFIGURED', 'Not Configured'
    SANDBOX_ACTIVE = 'SANDBOX_ACTIVE', 'Sandbox Active'
    LIVE_ACTIVE = 'LIVE_ACTIVE', 'Production Active'
    ERROR = 'ERROR', 'Connection Error'


class ABHAVerificationStatus(models.TextChoices):
    UNVERIFIED = 'UNVERIFIED', 'Unverified'
    OTP_PENDING = 'OTP_PENDING', 'OTP Pending'
    VERIFIED = 'VERIFIED', 'Verified via ABDM'
    LINKED = 'LINKED', 'Verified & Linked'
    FAILED = 'FAILED', 'Verification Failed'


class ABHAVerificationMethod(models.TextChoices):
    AADHAAR_OTP = 'AADHAAR_OTP', 'Aadhaar OTP (ABDM v3)'
    MOBILE_OTP = 'MOBILE_OTP', 'ABHA Mobile OTP'
    ABHA_QR = 'ABHA_QR', 'ABHA QR Code Scan'
    MANUAL_PENDING = 'MANUAL_PENDING', 'Manual Entry (Pending Verification)'


class ABDMConsentStatus(models.TextChoices):
    REQUESTED = 'REQUESTED', 'Requested'
    GRANTED = 'GRANTED', 'Granted'
    DENIED = 'DENIED', 'Denied'
    EXPIRED = 'EXPIRED', 'Expired'
    REVOKED = 'REVOKED', 'Revoked'


class ABDMExchangeStatus(models.TextChoices):
    REQUESTED = 'REQUESTED', 'Requested'
    PROCESSING = 'PROCESSING', 'Processing'
    TRANSFERRED = 'TRANSFERRED', 'Transferred (HIP)'
    RECEIVED = 'RECEIVED', 'Received (HIU)'
    FAILED = 'FAILED', 'Failed'


class ABDMIntegrationConfig(BaseUUIDModel):
    """
    Per-hospital ABDM HFR/HIP/HIU integration settings.
    Never stores client secrets in plaintext.
    """
    hospital = models.OneToOneField(Hospital, on_delete=models.CASCADE, related_name='abdm_config')
    environment = models.CharField(max_length=20, choices=ABDMEnvironment.choices, default=ABDMEnvironment.SANDBOX)
    integration_status = models.CharField(
        max_length=25,
        choices=ABDMIntegrationStatus.choices,
        default=ABDMIntegrationStatus.NOT_CONFIGURED,
    )
    client_identifier = models.CharField(max_length=150, blank=True, help_text="ABDM Gateway Client ID")
    encrypted_credentials_reference = models.TextField(
        blank=True,
        help_text="Encrypted ABDM client secret or vault reference (never plaintext)"
    )
    hip_id = models.CharField(max_length=100, blank=True, help_text="Health Information Provider (HFR Facility) ID")
    hiu_id = models.CharField(max_length=100, blank=True, help_text="Health Information User ID")
    bridge_id = models.CharField(max_length=100, blank=True, help_text="Registered ABDM Bridge ID")
    callback_base_url = models.URLField(max_length=300, blank=True)
    last_successful_sync = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'hms_abdm_configs'
        verbose_name = 'ABDM Integration Config'

    def set_client_secret(self, raw_secret: str):
        self.encrypted_credentials_reference = encrypt_sensitive(raw_secret)

    def get_client_secret(self) -> str:
        return decrypt_sensitive(self.encrypted_credentials_reference)

    @property
    def has_credentials(self) -> bool:
        return bool(self.client_identifier and self.encrypted_credentials_reference)

    def __str__(self):
        return f"ABDM Config [{self.hospital.code}] ({self.environment})"


class PatientABHAMapping(BaseUUIDModel):
    """
    Protected mapping linking an HMS PatientProfile to their national ABHA identity
    within a specific Hospital tenant. Never stores Aadhaar numbers or OTPs.
    """
    hospital = models.ForeignKey(Hospital, on_delete=models.PROTECT, related_name='abha_mappings')
    patient = models.ForeignKey(PatientProfile, on_delete=models.CASCADE, related_name='abha_mappings')
    abha_number_encrypted = models.TextField(blank=True)
    abha_number_masked = models.CharField(max_length=25, blank=True, db_index=True)
    abha_number_hash = models.CharField(max_length=64, blank=True, db_index=True)
    abha_address = models.CharField(max_length=150, blank=True, db_index=True, help_text="e.g. name@sbx or name@abdm")
    verification_status = models.CharField(
        max_length=20,
        choices=ABHAVerificationStatus.choices,
        default=ABHAVerificationStatus.UNVERIFIED,
        db_index=True,
    )
    verification_method = models.CharField(
        max_length=30,
        choices=ABHAVerificationMethod.choices,
        default=ABHAVerificationMethod.MANUAL_PENDING,
    )
    patient_authorized = models.BooleanField(default=False, help_text="Explicit patient authorization obtained before linking")
    abdm_txn_id = models.CharField(max_length=120, blank=True)
    verified_at = models.DateTimeField(null=True, blank=True)
    linked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'hms_patient_abha_mappings'
        constraints = [
            models.UniqueConstraint(fields=['hospital', 'patient'], name='uniq_hospital_patient_abha'),
        ]
        ordering = ['-updated_at']

    def set_abha_number(self, raw_abha: str):
        self.abha_number_encrypted = encrypt_sensitive(raw_abha)
        self.abha_number_masked = mask_abha_number(raw_abha)
        self.abha_number_hash = hash_abha_number(raw_abha)

    def get_abha_number(self) -> str:
        return decrypt_sensitive(self.abha_number_encrypted)

    def __str__(self):
        return f"{self.patient.medical_record_number} -> {self.abha_number_masked or self.abha_address} [{self.verification_status}]"


class ABDMConsentRecord(BaseUUIDModel):
    """
    ABDM HIE-CM Consent Request & Artefact lifecycle tracking.
    """
    hospital = models.ForeignKey(Hospital, on_delete=models.PROTECT, related_name='abdm_consents')
    patient = models.ForeignKey(PatientProfile, on_delete=models.CASCADE, related_name='abdm_consents')
    consent_request_id = models.CharField(max_length=100, unique=True, db_index=True)
    consent_artefact_id = models.CharField(max_length=100, blank=True, db_index=True)
    direction = models.CharField(
        max_length=20,
        choices=[('HIU_REQUESTED', 'HIU Outbound Request'), ('HIP_RECEIVED', 'HIP Inbound Consent')],
        default='HIU_REQUESTED',
    )
    consent_status = models.CharField(
        max_length=20,
        choices=ABDMConsentStatus.choices,
        default=ABDMConsentStatus.REQUESTED,
        db_index=True,
    )
    purpose = models.CharField(max_length=40, default='CAREMGT', help_text="ABDM purpose code (e.g. CAREMGT, PATRQT)")
    hi_types = models.JSONField(default=list, blank=True, help_text="Requested FHIR health info types")
    data_from = models.DateTimeField()
    data_to = models.DateTimeField()
    requested_by = models.CharField(max_length=150)
    requesting_facility_name = models.CharField(max_length=200, blank=True)
    artefact_payload = models.JSONField(default=dict, blank=True)
    granted_at = models.DateTimeField(null=True, blank=True)
    expiry_at = models.DateTimeField(db_index=True)
    revoked_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'hms_abdm_consent_records'
        ordering = ['-created_at']

    @property
    def is_valid_for_exchange(self) -> bool:
        if self.consent_status != ABDMConsentStatus.GRANTED:
            return False
        if self.revoked_at is not None:
            return False
        if self.expiry_at and self.expiry_at < timezone.now():
            return False
        return True

    def __str__(self):
        return f"Consent {self.consent_request_id} [{self.consent_status}]"


class ABDMHealthRecordExchange(BaseUUIDModel):
    """
    Tracks ABDM HIP/HIU FHIR health record exchange transactions without duplicating raw clinical records.
    """
    hospital = models.ForeignKey(Hospital, on_delete=models.PROTECT, related_name='abdm_exchanges')
    patient = models.ForeignKey(PatientProfile, on_delete=models.CASCADE, related_name='abdm_exchanges')
    consent = models.ForeignKey(ABDMConsentRecord, on_delete=models.PROTECT, related_name='exchanges')
    transaction_reference = models.CharField(max_length=100, unique=True, db_index=True)
    request_type = models.CharField(
        max_length=20,
        choices=[('HIP_PUSH', 'HIP Data Push'), ('HIU_PULL', 'HIU Data Request')],
        default='HIP_PUSH',
    )
    record_type = models.CharField(max_length=50, help_text="e.g. OPConsultRecord, PrescriptionRecord, DiagnosticReportRecord, DischargeSummaryRecord")
    exchange_status = models.CharField(
        max_length=20,
        choices=ABDMExchangeStatus.choices,
        default=ABDMExchangeStatus.REQUESTED,
        db_index=True,
    )
    fhir_bundle_id = models.CharField(max_length=100, blank=True)
    source_encounter_id = models.CharField(max_length=100, blank=True)
    error_message = models.TextField(blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = 'hms_abdm_record_exchanges'
        ordering = ['-created_at']

    def __str__(self):
        return f"Exchange {self.transaction_reference} ({self.record_type}) [{self.exchange_status}]"


class ABDMAuditLog(models.Model):
    """
    Immutable ABDM compliance & security audit trail.
    Automatically scrubs OTPs, Aadhaar numbers, tokens, and secrets.
    """
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    hospital = models.ForeignKey(Hospital, on_delete=models.SET_NULL, null=True, blank=True, related_name='abdm_audit_logs')
    patient = models.ForeignKey(PatientProfile, on_delete=models.SET_NULL, null=True, blank=True, related_name='abdm_audit_logs')
    actor_user_id = models.UUIDField(null=True, blank=True, db_index=True)
    actor_email = models.CharField(max_length=255, blank=True)
    operation = models.CharField(max_length=80, db_index=True)
    transaction_reference = models.CharField(max_length=120, blank=True, db_index=True)
    consent_reference = models.CharField(max_length=120, blank=True, db_index=True)
    outcome = models.CharField(max_length=30, default='SUCCESS', db_index=True)
    details = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        db_table = 'hms_abdm_audit_logs'
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        self.details = scrub_audit_details(self.details or {})
        super().save(*args, **kwargs)

    def delete(self, *args, **kwargs):
        from django.core.exceptions import PermissionDenied
        raise PermissionDenied("ABDM audit logs are immutable and cannot be deleted.")


class PMJAYEligibilityStatus(models.TextChoices):
    PENDING = 'PENDING', 'Pending Verification'
    VERIFIED = 'VERIFIED', 'Eligible (Verified)'
    INELIGIBLE = 'INELIGIBLE', 'Ineligible'


class PMJAYClaimStatus(models.TextChoices):
    ELIGIBILITY_CHECKED = 'ELIGIBILITY_CHECKED', 'Eligibility Checked'
    PREAUTH_SUBMITTED = 'PREAUTH_SUBMITTED', 'Pre-Auth Submitted'
    PREAUTH_APPROVED = 'PREAUTH_APPROVED', 'Pre-Auth Approved'
    TREATMENT_IN_PROGRESS = 'TREATMENT_IN_PROGRESS', 'Cashless Treatment Active'
    CLAIM_SUBMITTED = 'CLAIM_SUBMITTED', 'Claim Submitted to NHA/TMS'
    SETTLED = 'SETTLED', 'Settled by Government'
    REJECTED = 'REJECTED', 'Rejected / Queried'


class PMJAYBeneficiaryClaim(BaseUUIDModel):
    """
    Ayushman Bharat PM-JAY (₹5 Lakh Cashless Health Coverage) beneficiary eligibility,
    HBP package selection, pre-authorization, and claim settlement tracker.
    Strictly tenant-isolated per Hospital.
    """
    hospital = models.ForeignKey(Hospital, on_delete=models.PROTECT, related_name='pmjay_claims')
    patient = models.ForeignKey(PatientProfile, on_delete=models.CASCADE, related_name='pmjay_claims')
    pmjay_id = models.CharField(max_length=40, db_index=True, help_text="Ayushman Bharat PMJAY Card / AB-PMJAY ID")
    family_id = models.CharField(max_length=60, blank=True, help_text="SECC / Ration Card / Family ID")
    eligibility_status = models.CharField(
        max_length=20,
        choices=PMJAYEligibilityStatus.choices,
        default=PMJAYEligibilityStatus.VERIFIED,
        db_index=True,
    )
    package_code = models.CharField(max_length=30, db_index=True, help_text="Official HBP Package Code (e.g. S00102)")
    package_name = models.CharField(max_length=255)
    specialty = models.CharField(max_length=120, blank=True)
    package_rate = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    preauth_number = models.CharField(max_length=60, blank=True, db_index=True)
    claim_number = models.CharField(max_length=60, blank=True, db_index=True)
    claim_status = models.CharField(
        max_length=30,
        choices=PMJAYClaimStatus.choices,
        default=PMJAYClaimStatus.PREAUTH_SUBMITTED,
        db_index=True,
    )
    approved_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    settled_amount = models.DecimalField(max_digits=12, decimal_places=2, default=0)
    clinical_notes = models.TextField(blank=True)
    created_by_email = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = 'hms_pmjay_claims'
        ordering = ['-created_at']

    def __str__(self):
        return f"PMJAY {self.pmjay_id} - {self.package_code} ({self.claim_status})"


class DHIS2SubmissionLog(BaseUUIDModel):
    """
    Anonymized aggregate public health reporting log in official DHIS2 dataValueSets format.
    Never contains individual patient PII/PHI.
    """
    hospital = models.ForeignKey(Hospital, on_delete=models.PROTECT, related_name='dhis2_submissions')
    period = models.CharField(max_length=20, db_index=True, help_text="DHIS2 period e.g. 202611 or 2026-11-01_2026-11-30")
    org_unit_id = models.CharField(max_length=80, blank=True, default='HOSP-ORG-UNIT')
    dataset_id = models.CharField(max_length=80, blank=True, default='HMS_MONTHLY_PUBLIC_HEALTH')
    submission_mode = models.CharField(
        max_length=20,
        choices=[('EXPORT_JSON', 'DHIS2 JSON Export'), ('EXPORT_CSV', 'CSV Export'), ('API_PUSH', 'DHIS2 Web API Push')],
        default='EXPORT_JSON',
    )
    status = models.CharField(
        max_length=20,
        choices=[('GENERATED', 'Generated'), ('SUBMITTED', 'Submitted'), ('FAILED', 'Failed')],
        default='GENERATED',
    )
    summary_metrics = models.JSONField(default=dict, blank=True)
    payload_json = models.JSONField(default=dict, blank=True)
    submitted_by_email = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = 'hms_dhis2_submissions'
        ordering = ['-created_at']

    def __str__(self):
        return f"DHIS2 {self.hospital.code} [{self.period}] ({self.status})"
