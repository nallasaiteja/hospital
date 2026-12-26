import re
import uuid
from decimal import Decimal
from rest_framework import serializers

NAME_PATTERN = re.compile(r"^[A-Za-z]+(?:[ '\-][A-Za-z]+)*$")
PHONE_PATTERN = re.compile(r"^(?:\+91)?\d{10}$")


def validate_person_name(value: str, field_label: str = 'Name', allow_blank: bool = False) -> str:
    cleaned = (value or '').strip()
    if not cleaned:
        if allow_blank:
            return ''
        raise serializers.ValidationError(f"{field_label} is required and cannot be blank.")
    if not NAME_PATTERN.match(cleaned):
        raise serializers.ValidationError(
            f"{field_label} must contain only letters (spaces, hyphens, or apostrophes allowed) and cannot include numbers or special characters."
        )
    return cleaned


def validate_mobile_phone(value: str, allow_blank: bool = True) -> str:
    cleaned = (value or '').strip()
    if not cleaned:
        if allow_blank:
            return ''
        raise serializers.ValidationError("Phone number is required.")
    compact = re.sub(r'[\s-]+', '', cleaned)
    if not PHONE_PATTERN.match(compact):
        raise serializers.ValidationError(
            "Please enter a valid 10-digit mobile number (e.g., 9876543210 or +91 98765 43210)."
        )
    return re.sub(r'\s+', ' ', cleaned)
from apps.core.models import Branch, Department
from apps.authentication.models import (
    Role,
    RoleEnum,
    Permission,
    UserProfile,
    StaffProfile,
    PatientProfile,
    PatientStatusEnum,
    ConsentType,
    ConsentStatus,
    PatientConsent,
    PatientDocument,
    GenderEnum,
    BloodGroupEnum,
    StaffStatus,
    SecurityAuditEvent,
    SecurityEventType,
)


class PermissionSerializer(serializers.ModelSerializer):
    class Meta:
        model = Permission
        fields = ['id', 'code', 'name', 'module', 'description']


class RoleSerializer(serializers.ModelSerializer):
    permissions = PermissionSerializer(many=True, read_only=True)

    class Meta:
        model = Role
        fields = ['id', 'name', 'display_name', 'description', 'permissions']


class UserProfileSerializer(serializers.ModelSerializer):
    role = RoleSerializer(read_only=True)

    class Meta:
        model = UserProfile
        fields = [
            'id',
            'supabase_user_id',
            'email',
            'first_name',
            'last_name',
            'phone_number',
            'role',
            'avatar_url',
            'preferred_language',
            'is_verified',
            'is_active',
            'created_at',
            'updated_at',
        ]


class StaffProfileSerializer(serializers.ModelSerializer):
    user_profile = UserProfileSerializer(read_only=True)
    hospital_name = serializers.CharField(source='hospital.name', read_only=True, default=None)
    hospital_code = serializers.CharField(source='hospital.code', read_only=True, default=None)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True, default=None)

    class Meta:
        model = StaffProfile
        fields = [
            'id',
            'employee_id',
            'user_profile',
            'hospital',
            'hospital_name',
            'hospital_code',
            'branch',
            'branch_name',
            'department',
            'department_name',
            'designation',
            'specialization',
            'medical_license_number',
            'qualification',
            'consultation_fee',
            'status',
            'is_on_duty',
            'joining_date',
        ]


class PatientConsentSerializer(serializers.ModelSerializer):
    recorded_by_name = serializers.CharField(source='recorded_by.user_profile.full_name', read_only=True)

    class Meta:
        model = PatientConsent
        fields = [
            'id',
            'patient',
            'consent_type',
            'status',
            'recorded_by',
            'recorded_by_name',
            'recorded_at',
            'document_url',
            'notes',
            'revocation_reason',
            'revoked_at',
            'created_at',
        ]
        read_only_fields = ['id', 'created_at']


class PatientDocumentSerializer(serializers.ModelSerializer):
    uploaded_by_name = serializers.CharField(source='uploaded_by.user_profile.full_name', read_only=True)

    class Meta:
        model = PatientDocument
        fields = [
            'id',
            'patient',
            'document_type',
            'title',
            'file_url',
            'file_size_kb',
            'mime_type',
            'uploaded_by',
            'uploaded_by_name',
            'notes',
            'created_at',
        ]
        read_only_fields = ['id', 'created_at']


class PatientProfileSerializer(serializers.ModelSerializer):
    user_profile = UserProfileSerializer(read_only=True)
    primary_branch_name = serializers.CharField(source='primary_branch.name', read_only=True)
    age = serializers.IntegerField(read_only=True)
    merged_into_mrn = serializers.CharField(source='merged_into.medical_record_number', read_only=True)
    consents_count = serializers.IntegerField(source='consents.count', read_only=True)
    documents_count = serializers.IntegerField(source='documents.count', read_only=True)

    class Meta:
        model = PatientProfile
        fields = [
            'id',
            'medical_record_number',
            'user_profile',
            'status',
            'merged_into',
            'merged_into_mrn',
            'primary_branch',
            'primary_branch_name',
            'date_of_birth',
            'age',
            'gender',
            'blood_group',
            'photo_url',
            'address',
            'city',
            'state',
            'postal_code',
            'country',
            'emergency_contact_name',
            'emergency_contact_phone',
            'emergency_contact_relation',
            'allergies',
            'chronic_conditions',
            'past_medical_history',
            'past_surgical_history',
            'family_history',
            'social_history',
            'insurance_provider',
            'insurance_policy_number',
            'aadhaar_number',
            'govt_id_type',
            'govt_id_number',
            'referred_by_doctor',
            'referred_by_phone',
            'consents_count',
            'documents_count',
            'created_at',
            'updated_at',
        ]

    @staticmethod
    def _mask_aadhaar(value: str) -> str:
        digits = ''.join(ch for ch in (value or '') if ch.isdigit())
        if len(digits) == 12:
            return f"XXXX-XXXX-{digits[-4:]}"
        return value or ''

    def to_representation(self, instance):
        rep = super().to_representation(instance)
        if rep.get('aadhaar_number'):
            rep['aadhaar_number'] = self._mask_aadhaar(rep['aadhaar_number'])
        if rep.get('govt_id_type') == 'AADHAAR' and rep.get('govt_id_number'):
            rep['govt_id_number'] = self._mask_aadhaar(rep['govt_id_number'])
        return rep


class PatientProfileInitSerializer(serializers.Serializer):
    """
    Initializes a patient profile for an authenticated Supabase user.
    Strictly forces role to PATIENT server-side.
    """
    first_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    phone_number = serializers.CharField(max_length=25, required=False, allow_blank=True)
    primary_branch_id = serializers.UUIDField(required=False, allow_null=True)
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    gender = serializers.ChoiceField(choices=GenderEnum.choices, default=GenderEnum.OTHER)
    blood_group = serializers.ChoiceField(choices=BloodGroupEnum.choices, required=False, allow_blank=True)
    address = serializers.CharField(required=False, allow_blank=True)
    city = serializers.CharField(max_length=100, required=False, allow_blank=True)
    state = serializers.CharField(max_length=100, required=False, allow_blank=True)
    postal_code = serializers.CharField(max_length=20, required=False, allow_blank=True)
    emergency_contact_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    emergency_contact_phone = serializers.CharField(max_length=25, required=False, allow_blank=True)
    emergency_contact_relation = serializers.CharField(max_length=50, required=False, allow_blank=True)
    allergies = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    chronic_conditions = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    insurance_provider = serializers.CharField(max_length=150, required=False, allow_blank=True)
    insurance_policy_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    aadhaar_number = serializers.CharField(max_length=20, required=False, allow_blank=True)
    govt_id_type = serializers.CharField(max_length=40, required=False, allow_blank=True)
    govt_id_number = serializers.CharField(max_length=60, required=False, allow_blank=True)
    referred_by_doctor = serializers.CharField(max_length=150, required=False, allow_blank=True)
    referred_by_phone = serializers.CharField(max_length=25, required=False, allow_blank=True)

    def validate_first_name(self, value):
        return validate_person_name(value, 'First name', allow_blank=True)

    def validate_last_name(self, value):
        return validate_person_name(value, 'Last name', allow_blank=True)

    def validate_phone_number(self, value):
        return validate_mobile_phone(value, allow_blank=True)


class PatientRegistrationSerializer(serializers.Serializer):
    """
    Staff patient registration workflow (walk-in or referred patients).
    Generates unique MRN and UserProfile safely on backend.
    """
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100, required=False, allow_blank=True)
    email = serializers.EmailField(required=False, allow_blank=True)
    phone_number = serializers.CharField(max_length=25, required=False, allow_blank=True)
    primary_branch_id = serializers.UUIDField()
    date_of_birth = serializers.DateField(required=False, allow_null=True)
    gender = serializers.ChoiceField(choices=GenderEnum.choices, default=GenderEnum.OTHER)
    blood_group = serializers.ChoiceField(choices=BloodGroupEnum.choices, required=False, allow_blank=True)
    photo_url = serializers.URLField(required=False, allow_blank=True)
    address = serializers.CharField(required=False, allow_blank=True)
    city = serializers.CharField(max_length=100, required=False, allow_blank=True)
    state = serializers.CharField(max_length=100, required=False, allow_blank=True)
    postal_code = serializers.CharField(max_length=20, required=False, allow_blank=True)
    country = serializers.CharField(max_length=100, required=False, default='India')
    emergency_contact_name = serializers.CharField(max_length=120, required=False, allow_blank=True)
    emergency_contact_phone = serializers.CharField(max_length=25, required=False, allow_blank=True)
    emergency_contact_relation = serializers.CharField(max_length=50, required=False, allow_blank=True)
    allergies = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    chronic_conditions = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    past_medical_history = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    past_surgical_history = serializers.ListField(child=serializers.CharField(), required=False, default=list)
    family_history = serializers.CharField(required=False, allow_blank=True)
    social_history = serializers.CharField(required=False, allow_blank=True)
    insurance_provider = serializers.CharField(max_length=150, required=False, allow_blank=True)
    insurance_policy_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    aadhaar_number = serializers.CharField(max_length=20, required=False, allow_blank=True)
    govt_id_type = serializers.CharField(max_length=40, required=False, allow_blank=True)
    govt_id_number = serializers.CharField(max_length=60, required=False, allow_blank=True)
    referred_by_doctor = serializers.CharField(max_length=150, required=False, allow_blank=True)
    referred_by_phone = serializers.CharField(max_length=25, required=False, allow_blank=True)
    # Optional initial consent
    initial_consent_type = serializers.ChoiceField(choices=ConsentType.choices, required=False, allow_blank=True)
    initial_consent_notes = serializers.CharField(required=False, allow_blank=True)

    def validate_first_name(self, value):
        return validate_person_name(value, 'First name', allow_blank=False)

    def validate_last_name(self, value):
        return validate_person_name(value, 'Last name', allow_blank=True)

    def validate_phone_number(self, value):
        return validate_mobile_phone(value, allow_blank=True)


class PatientMedicalHistoryUpdateSerializer(serializers.Serializer):
    """
    Authorized clinical updates for medical history, allergies, chronic conditions.
    """
    allergies = serializers.ListField(child=serializers.CharField(), required=False)
    chronic_conditions = serializers.ListField(child=serializers.CharField(), required=False)
    past_medical_history = serializers.ListField(child=serializers.CharField(), required=False)
    past_surgical_history = serializers.ListField(child=serializers.CharField(), required=False)
    family_history = serializers.CharField(required=False, allow_blank=True)
    social_history = serializers.CharField(required=False, allow_blank=True)


class PatientMergeSerializer(serializers.Serializer):
    """
    Authorized merging of duplicate patient records with transactional safety.
    """
    source_patient_id = serializers.UUIDField(help_text="Patient record to be merged and retired")
    target_patient_id = serializers.UUIDField(help_text="Surviving master patient record")
    reason = serializers.CharField(max_length=500, help_text="Reason for merging duplicate records")



class StaffProvisioningSerializer(serializers.Serializer):
    """
    Used exclusively by Administrators to provision staff members.
    Public registration is strictly prohibited.
    """
    email = serializers.EmailField()
    first_name = serializers.CharField(max_length=100)
    last_name = serializers.CharField(max_length=100)
    phone_number = serializers.CharField(max_length=25, required=False, allow_blank=True)
    role = serializers.ChoiceField(choices=[
        (r.value, r.label) for r in RoleEnum if r != RoleEnum.PATIENT
    ])
    branch_id = serializers.UUIDField()
    department_id = serializers.UUIDField(required=False, allow_null=True)
    designation = serializers.CharField(max_length=120)
    specialization = serializers.CharField(max_length=150, required=False, allow_blank=True)
    medical_license_number = serializers.CharField(max_length=100, required=False, allow_blank=True)
    qualification = serializers.CharField(max_length=200, required=False, allow_blank=True)
    consultation_fee = serializers.DecimalField(max_digits=10, decimal_places=2, default=Decimal('0.00'))
    password = serializers.CharField(max_length=128, required=False, allow_blank=True)
    allowed_modules = serializers.ListField(
        child=serializers.CharField(max_length=50),
        required=False,
        allow_null=True,
    )

    def validate_branch_id(self, value):
        if not Branch.objects.filter(id=value, is_active=True).exists():
            raise serializers.ValidationError("Active hospital branch not found with this ID.")
        return value

    def validate_department_id(self, value):
        if value and not Department.objects.filter(id=value, is_active=True).exists():
            raise serializers.ValidationError("Active hospital department not found with this ID.")
        return value


# =====================================================================
# SECTION 4: FINANCIAL APPROVAL LIMITS & AUDIT SERIALIZERS
# =====================================================================

from apps.authentication.models import (
    FinancialApprovalPolicy,
    FinancialApprovalRequest,
    SecurityAuditEvent,
    FinancialOperationType,
    ApprovalRequestStatus,
    SecurityEventType
)


class FinancialApprovalPolicySerializer(serializers.ModelSerializer):
    operation_type_display = serializers.CharField(source='get_operation_type_display', read_only=True)
    approver_role_name = serializers.CharField(source='approver_role.name', read_only=True)
    approver_role_display = serializers.CharField(source='approver_role.display_name', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True, default=None)

    class Meta:
        model = FinancialApprovalPolicy
        fields = [
            'id',
            'operation_type',
            'operation_type_display',
            'min_amount',
            'max_amount',
            'approver_role',
            'approver_role_name',
            'approver_role_display',
            'requires_separation_of_duties',
            'branch',
            'branch_name',
            'description',
            'created_at',
        ]


class FinancialApprovalRequestSerializer(serializers.ModelSerializer):
    operation_type_display = serializers.CharField(source='get_operation_type_display', read_only=True)
    requested_by_name = serializers.CharField(source='requested_by.user_profile.full_name', read_only=True)
    requested_by_role = serializers.CharField(source='requested_by.user_profile.role.display_name', read_only=True)
    reviewed_by_name = serializers.CharField(source='reviewed_by.user_profile.full_name', read_only=True, default=None)
    branch_name = serializers.CharField(source='branch.name', read_only=True, default=None)

    class Meta:
        model = FinancialApprovalRequest
        fields = [
            'id',
            'request_number',
            'operation_type',
            'operation_type_display',
            'entity_type',
            'entity_id',
            'amount',
            'reason',
            'requested_by',
            'requested_by_name',
            'requested_by_role',
            'branch',
            'branch_name',
            'status',
            'reviewed_by',
            'reviewed_by_name',
            'reviewed_at',
            'review_comments',
            'requires_separation_of_duties',
            'created_at',
        ]


class SecurityAuditEventSerializer(serializers.ModelSerializer):
    event_type_display = serializers.CharField(source='get_event_type_display', read_only=True)
    timestamp = serializers.DateTimeField(source='created_at', read_only=True)
    severity = serializers.SerializerMethodField()
    action_summary = serializers.SerializerMethodField()
    actor_role = serializers.SerializerMethodField()

    class Meta:
        model = SecurityAuditEvent
        fields = [
            'id',
            'event_type',
            'event_type_display',
            'timestamp',
            'severity',
            'action_summary',
            'actor_role',
            'actor_email',
            'actor_user_id',
            'target_user_id',
            'target_user_email',
            'ip_address',
            'user_agent',
            'details',
            'created_at',
        ]

    def get_severity(self, obj):
        if obj.event_type in [SecurityEventType.UNAUTHORIZED_ACCESS_ATTEMPT, SecurityEventType.FINANCIAL_REJECTED]:
            return 'CRITICAL'
        if obj.event_type in [SecurityEventType.USER_STATUS_CHANGED, SecurityEventType.PASSWORD_RESET_REQUESTED]:
            return 'WARNING'
        return 'INFO'

    def get_action_summary(self, obj):
        display = obj.get_event_type_display()
        if obj.target_user_email:
            return f"{display} for {obj.target_user_email}"
        if obj.details and isinstance(obj.details, dict):
            if 'request_number' in obj.details:
                return f"{display} - Req #{obj.details['request_number']}"
            if 'role' in obj.details:
                return f"{display} - Role: {obj.details['role']}"
        return f"{display} by {obj.actor_email or 'System'}"

    def get_actor_role(self, obj):
        if obj.details and isinstance(obj.details, dict) and 'actor_role' in obj.details:
            return obj.details['actor_role']
        return 'STAFF'


class UserManagementUpdateSerializer(serializers.Serializer):
    first_name = serializers.CharField(required=False, max_length=100)
    last_name = serializers.CharField(required=False, max_length=100)
    phone_number = serializers.CharField(required=False, max_length=25, allow_blank=True)
    role = serializers.CharField(required=False)
    role_name = serializers.CharField(required=False)
    is_active = serializers.BooleanField(required=False)
    staff_status = serializers.ChoiceField(
        choices=[('ACTIVE', 'Active'), ('ON_LEAVE', 'On Leave'), ('SUSPENDED', 'Suspended'), ('RESIGNED', 'Resigned')],
        required=False,
    )
    branch_id = serializers.UUIDField(required=False, allow_null=True)
    department_id = serializers.UUIDField(required=False, allow_null=True)
    designation = serializers.CharField(required=False, max_length=120)
    allowed_modules = serializers.ListField(
        child=serializers.CharField(max_length=50),
        required=False,
        allow_null=True,
    )

    def validate(self, attrs):
        if 'role' in attrs and 'role_name' not in attrs:
            attrs['role_name'] = attrs['role']
        return attrs

