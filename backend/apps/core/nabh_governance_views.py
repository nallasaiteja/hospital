"""
NABH Core Digital Governance APIs:
- AAC.1a / AAC.5b: Configurable Clinical & Registration Form Templates (mandatory/optional fields)
- DOM.4a / DOM.4b / DOM.4c: Hospital Password Policy, Auto Screen Lock & Failed-Login Lockout
"""
from datetime import timedelta
from django.utils import timezone
from rest_framework import serializers, status, views, viewsets
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from apps.authentication.models import RoleEnum, SecurityAuditEvent, SecurityEventType
from apps.authentication.permissions import IsStaffMember, resolve_user_profile
from apps.core.models import (
    Hospital,
    ClinicalFormTemplate,
    HospitalSecurityPolicy,
    LoginAttemptTracker,
)


DEFAULT_TEMPLATES = [
    {
        'template_type': 'PATIENT_REGISTRATION',
        'name': 'Standard Patient Registration Form',
        'description': 'Configurable mandatory and optional patient demographic & ID fields.',
        'is_default': True,
        'fields_config': [
            {'key': 'first_name', 'label': 'First Name', 'field_type': 'text', 'mandatory': True, 'editable': True},
            {'key': 'last_name', 'label': 'Last Name', 'field_type': 'text', 'mandatory': True, 'editable': True},
            {'key': 'phone_number', 'label': 'Mobile Phone Number', 'field_type': 'tel', 'mandatory': True, 'editable': True},
            {'key': 'date_of_birth', 'label': 'Date of Birth', 'field_type': 'date', 'mandatory': False, 'editable': True},
            {'key': 'gender', 'label': 'Gender', 'field_type': 'select', 'mandatory': True, 'editable': True},
            {'key': 'govt_id_number', 'label': 'Government ID (Aadhaar/PAN/ABHA)', 'field_type': 'text', 'mandatory': False, 'editable': True},
            {'key': 'address', 'label': 'Residential Address', 'field_type': 'textarea', 'mandatory': False, 'editable': True},
            {'key': 'emergency_contact_name', 'label': 'Emergency Contact Name', 'field_type': 'text', 'mandatory': False, 'editable': True},
            {'key': 'insurance_provider', 'label': 'Insurance Provider', 'field_type': 'text', 'mandatory': False, 'editable': True},
        ],
    },
    {
        'template_type': 'ADMISSION_FORM',
        'name': 'Standard IPD Admission Form',
        'description': 'Inpatient planned, emergency, and day-care admission template.',
        'is_default': True,
        'fields_config': [
            {'key': 'patient_id', 'label': 'Patient', 'field_type': 'select', 'mandatory': True, 'editable': False},
            {'key': 'admitting_doctor_id', 'label': 'Admitting Doctor', 'field_type': 'select', 'mandatory': True, 'editable': True},
            {'key': 'admission_source', 'label': 'Admission Type (Planned/Emergency/Day Care)', 'field_type': 'select', 'mandatory': True, 'editable': True},
            {'key': 'initial_diagnosis', 'label': 'Provisional Diagnosis', 'field_type': 'textarea', 'mandatory': False, 'editable': True},
            {'key': 'requested_ward_type', 'label': 'Ward / Room Category', 'field_type': 'select', 'mandatory': False, 'editable': True},
            {'key': 'admission_deposit', 'label': 'Admission Advance Deposit', 'field_type': 'number', 'mandatory': False, 'editable': True},
        ],
    },
    {
        'template_type': 'DISCHARGE_SUMMARY',
        'name': 'NABH Standard Discharge Summary',
        'description': 'Structured clinical discharge summary template.',
        'is_default': True,
        'fields_config': [
            {'key': 'discharge_condition', 'label': 'Condition at Discharge', 'field_type': 'select', 'mandatory': True, 'editable': True},
            {'key': 'discharge_summary', 'label': 'Hospital Course & Significant Findings', 'field_type': 'textarea', 'mandatory': True, 'editable': True},
            {'key': 'follow_up_instructions', 'label': 'Follow-up & Red-Flag Instructions', 'field_type': 'textarea', 'mandatory': True, 'editable': True},
            {'key': 'discharge_medications', 'label': 'Discharge Medications', 'field_type': 'list', 'mandatory': False, 'editable': True},
        ],
    },
    {
        'template_type': 'PROGRESS_NOTE',
        'name': 'Daily Clinical Progress Note (SOAP)',
        'description': 'Structured Subjective / Objective / Assessment / Plan note template.',
        'is_default': True,
        'fields_config': [
            {'key': 'subjective', 'label': 'Subjective Complaints', 'field_type': 'textarea', 'mandatory': True, 'editable': True},
            {'key': 'objective', 'label': 'Objective Examination & Vitals', 'field_type': 'textarea', 'mandatory': True, 'editable': True},
            {'key': 'assessment', 'label': 'Clinical Assessment', 'field_type': 'textarea', 'mandatory': True, 'editable': True},
            {'key': 'plan', 'label': 'Treatment Plan', 'field_type': 'textarea', 'mandatory': True, 'editable': True},
        ],
    },
]


def _resolve_hospital(request):
    hospital = getattr(request, 'active_hospital', None)
    if hospital:
        return hospital
    prof = resolve_user_profile(request)
    staff = getattr(prof, 'staff_profile', None) if prof else None
    if staff and staff.hospital:
        return staff.hospital
    return Hospital.objects.first()


class ClinicalFormTemplateSerializer(serializers.ModelSerializer):
    class Meta:
        model = ClinicalFormTemplate
        fields = '__all__'
        read_only_fields = ['hospital', 'updated_by_email']


class ClinicalFormTemplateViewSet(viewsets.ModelViewSet):
    """
    NABH AAC.1a / AAC.5b: Manage configurable templates with mandatory/non-mandatory fields.
    """
    serializer_class = ClinicalFormTemplateSerializer
    permission_classes = [IsAuthenticated, IsStaffMember]

    def get_queryset(self):
        hospital = _resolve_hospital(self.request)
        qs = ClinicalFormTemplate.objects.all()
        if hospital:
            qs = qs.filter(hospital=hospital)
            if not qs.exists():
                for tpl in DEFAULT_TEMPLATES:
                    ClinicalFormTemplate.objects.create(hospital=hospital, **tpl)
                qs = ClinicalFormTemplate.objects.filter(hospital=hospital)
        tpl_type = self.request.query_params.get('template_type')
        if tpl_type:
            qs = qs.filter(template_type=tpl_type)
        return qs

    def perform_create(self, serializer):
        hospital = _resolve_hospital(self.request)
        serializer.save(hospital=hospital, updated_by_email=getattr(self.request.user, 'email', ''))

    def perform_update(self, serializer):
        serializer.save(updated_by_email=getattr(self.request.user, 'email', ''))


class HospitalSecurityPolicySerializer(serializers.ModelSerializer):
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)

    class Meta:
        model = HospitalSecurityPolicy
        fields = '__all__'
        read_only_fields = ['hospital', 'updated_by_email']


class HospitalSecurityPolicyView(views.APIView):
    """
    NABH DOM.4a / DOM.4b / DOM.4c:
    GET returns active hospital security policy (password complexity, auto screen lock, login lockout).
    PATCH updates policy (restricted to Hospital Admin / Super Admin).
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        hospital = _resolve_hospital(request)
        if not hospital:
            return Response({
                'min_password_length': 8,
                'require_uppercase': True,
                'require_number': True,
                'require_special_char': True,
                'password_expiry_days': 90,
                'auto_screen_lock_enabled': True,
                'auto_screen_lock_minutes': 15,
                'lockout_enabled': True,
                'max_failed_login_attempts': 5,
                'lockout_duration_minutes': 30,
            })
        policy, _ = HospitalSecurityPolicy.objects.get_or_create(hospital=hospital)
        return Response(HospitalSecurityPolicySerializer(policy).data)

    def patch(self, request):
        prof = resolve_user_profile(request)
        role_name = prof.role.name if (prof and prof.role) else ''
        if not request.user.is_superuser and role_name not in {
            RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN, RoleEnum.HOSPITAL_ADMIN
        }:
            return Response({'error': 'Administrator privileges required to modify security policy.'}, status=status.HTTP_403_FORBIDDEN)

        hospital = _resolve_hospital(request)
        if not hospital:
            return Response({'error': 'No active hospital found.'}, status=status.HTTP_400_BAD_REQUEST)

        policy, _ = HospitalSecurityPolicy.objects.get_or_create(hospital=hospital)
        serializer = HospitalSecurityPolicySerializer(policy, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        serializer.save(updated_by_email=getattr(request.user, 'email', ''))
        return Response(serializer.data)


class LoginLockoutCheckView(views.APIView):
    """
    NABH DOM.4c: Failed-Login Account Lockout Enforcement Endpoint.
    Supports:
      - CHECK: returns whether email is currently locked out
      - RECORD_FAILURE: increments failed attempts and locks after threshold
      - RESET: clears failed attempts upon successful authentication (or admin unlock)
    """
    permission_classes = [AllowAny]

    @staticmethod
    def _get_lockout_policy(email: str):
        from apps.authentication.models import UserProfile
        prof = UserProfile.objects.select_related('staff_profile__hospital').filter(email__iexact=email).first()
        hospital = None
        if prof and getattr(prof, 'staff_profile', None) and prof.staff_profile.hospital:
            hospital = prof.staff_profile.hospital
        else:
            hospital = Hospital.objects.first()
        if hospital:
            policy, _ = HospitalSecurityPolicy.objects.get_or_create(hospital=hospital)
            return policy.lockout_enabled, policy.max_failed_login_attempts, policy.lockout_duration_minutes
        return True, 5, 30

    def post(self, request):
        email = str(request.data.get('email') or '').strip().lower()
        action = str(request.data.get('action') or 'CHECK').upper()
        if not email:
            return Response({'error': 'email is required.'}, status=status.HTTP_400_BAD_REQUEST)

        lockout_enabled, max_attempts, lockout_minutes = self._get_lockout_policy(email)
        tracker, _ = LoginAttemptTracker.objects.get_or_create(email=email)
        now = timezone.now()
        req_ip = (request.META.get('HTTP_X_FORWARDED_FOR', '').split(',')[0].strip() or request.META.get('REMOTE_ADDR'))

        # Auto-expire past lockouts
        if tracker.locked_until and tracker.locked_until <= now:
            tracker.failed_attempts = 0
            tracker.locked_until = None
            tracker.save(update_fields=['failed_attempts', 'locked_until'])

        if action == 'RESET':
            tracker.failed_attempts = 0
            tracker.locked_until = None
            tracker.save(update_fields=['failed_attempts', 'locked_until'])
            return Response({'locked': False, 'failed_attempts': 0, 'max_attempts': max_attempts})

        if action == 'RECORD_FAILURE':
            if not lockout_enabled:
                return Response({'locked': False, 'failed_attempts': tracker.failed_attempts, 'max_attempts': max_attempts})
            tracker.failed_attempts += 1
            tracker.last_failed_at = now
            tracker.last_ip = req_ip or None
            if tracker.failed_attempts >= max_attempts:
                tracker.locked_until = now + timedelta(minutes=lockout_minutes)
                tracker.save()
                try:
                    SecurityAuditEvent.objects.create(
                        event_type=SecurityEventType.LOGIN_FAILURE,
                        actor_email=email,
                        ip_address=(req_ip or '')[:50],
                        details={
                            'reason': 'ACCOUNT_LOCKED_FAILED_ATTEMPTS',
                            'failed_attempts': tracker.failed_attempts,
                            'lockout_minutes': lockout_minutes,
                        },
                    )
                except Exception:
                    pass
                return Response(
                    {
                        'locked': True,
                        'error': f"Account temporarily locked after {tracker.failed_attempts} failed login attempts. Try again in {lockout_minutes} minutes or contact Hospital Admin.",
                        'locked_until': tracker.locked_until.isoformat(),
                        'remaining_minutes': lockout_minutes,
                        'failed_attempts': tracker.failed_attempts,
                        'max_attempts': max_attempts,
                    },
                    status=status.HTTP_423_LOCKED,
                )
            tracker.save()
            remaining_tries = max(0, max_attempts - tracker.failed_attempts)
            return Response({
                'locked': False,
                'failed_attempts': tracker.failed_attempts,
                'attempts_remaining': remaining_tries,
                'max_attempts': max_attempts,
            })

        # Default: CHECK
        if lockout_enabled and tracker.locked_until and tracker.locked_until > now:
            rem_mins = max(1, int((tracker.locked_until - now).total_seconds() // 60) + 1)
            return Response(
                {
                    'locked': True,
                    'error': f"Account is locked due to repeated failed login attempts. Please wait {rem_mins} minute(s) or contact your Hospital Administrator.",
                    'locked_until': tracker.locked_until.isoformat(),
                    'remaining_minutes': rem_mins,
                    'failed_attempts': tracker.failed_attempts,
                    'max_attempts': max_attempts,
                },
                status=status.HTTP_423_LOCKED,
            )

        return Response({
            'locked': False,
            'failed_attempts': tracker.failed_attempts,
            'attempts_remaining': max(0, max_attempts - tracker.failed_attempts),
            'max_attempts': max_attempts,
        })
