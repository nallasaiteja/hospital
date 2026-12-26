import uuid
from datetime import timedelta
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny

from apps.authentication.models import PatientProfile, RoleEnum
from apps.authentication.permissions import resolve_user_profile
from apps.core.tenant_queryset import filter_queryset_by_tenant
from apps.abdm.models import (
    ABDMIntegrationConfig,
    ABDMIntegrationStatus,
    ABDMEnvironment,
    PatientABHAMapping,
    ABHAVerificationStatus,
    ABHAVerificationMethod,
    ABDMConsentRecord,
    ABDMConsentStatus,
    ABDMHealthRecordExchange,
    ABDMExchangeStatus,
    ABDMAuditLog,
)
from apps.abdm.serializers import (
    ABDMIntegrationConfigSerializer,
    PatientABHAMappingSerializer,
    ABDMConsentRecordSerializer,
    ABDMHealthRecordExchangeSerializer,
    ABDMAuditLogSerializer,
)
from apps.abdm.crypto import normalize_abha_number, hash_abha_number
from apps.abdm.gateway_client import ABDMGatewayClient, ABDMGatewayError, parse_and_validate_abha_qr
from apps.abdm.fhir_mapper import build_fhir_document_bundle, validate_fhir_bundle


def _audit_abdm(request, operation, hospital=None, patient=None, txn_ref='', consent_ref='', outcome='SUCCESS', details=None):
    prof = resolve_user_profile(request) if getattr(request, 'user', None) and request.user.is_authenticated else None
    ABDMAuditLog.objects.create(
        hospital=hospital or getattr(request, 'active_hospital', None),
        patient=patient,
        actor_user_id=prof.supabase_user_id if prof else None,
        actor_email=prof.email if prof else 'abdm-gateway-callback',
        operation=operation,
        transaction_reference=str(txn_ref or ''),
        consent_reference=str(consent_ref or ''),
        outcome=outcome,
        details=details or {},
    )


def _get_or_create_config(hospital):
    cfg, _ = ABDMIntegrationConfig.objects.get_or_create(hospital=hospital)
    return cfg


class ABDMConfigView(APIView):
    """View or update per-hospital ABDM Sandbox/Production credentials & HFR IDs."""
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def get(self, request):
        hospital = getattr(request, 'active_hospital', None)
        if not hospital:
            return Response({'error': 'Active hospital tenant required.'}, status=status.HTTP_400_BAD_REQUEST)
        cfg = _get_or_create_config(hospital)
        return Response(ABDMIntegrationConfigSerializer(cfg).data)

    def patch(self, request):
        role_name = getattr(request, 'active_role_name', None)
        if role_name not in (RoleEnum.SUPER_ADMIN, RoleEnum.HOSPITAL_ADMIN):
            return Response({'error': 'Only Hospital Administrators can update ABDM credentials.'}, status=status.HTTP_403_FORBIDDEN)
        hospital = getattr(request, 'active_hospital', None)
        if not hospital:
            return Response({'error': 'Active hospital tenant required.'}, status=status.HTTP_400_BAD_REQUEST)

        cfg = _get_or_create_config(hospital)
        for field in ('environment', 'client_identifier', 'hip_id', 'hiu_id', 'bridge_id', 'callback_base_url'):
            if field in request.data:
                setattr(cfg, field, request.data[field])
        if request.data.get('client_secret'):
            cfg.set_client_secret(request.data['client_secret'])
        if cfg.has_credentials:
            cfg.integration_status = (
                ABDMIntegrationStatus.LIVE_ACTIVE
                if cfg.environment == ABDMEnvironment.PRODUCTION
                else ABDMIntegrationStatus.SANDBOX_ACTIVE
            )
        cfg.save()
        _audit_abdm(request, 'ABDM_CONFIG_UPDATED', hospital=hospital, details={'environment': cfg.environment, 'hip_id': cfg.hip_id})
        return Response(ABDMIntegrationConfigSerializer(cfg).data)


class ABDMDashboardView(APIView):
    """Hospital-scoped ABHA/ABDM Integration Dashboard metrics."""
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def get(self, request):
        hospital = getattr(request, 'active_hospital', None)
        if not hospital:
            return Response({'error': 'Active hospital tenant required.'}, status=status.HTTP_400_BAD_REQUEST)

        cfg = _get_or_create_config(hospital)
        mappings = PatientABHAMapping.objects.filter(hospital=hospital)
        consents = ABDMConsentRecord.objects.filter(hospital=hospital)
        exchanges = ABDMHealthRecordExchange.objects.filter(hospital=hospital)
        audits = ABDMAuditLog.objects.filter(hospital=hospital)[:20]

        return Response({
            'config': ABDMIntegrationConfigSerializer(cfg).data,
            'metrics': {
                'total_abha_mappings': mappings.count(),
                'verified_abha_count': mappings.filter(verification_status__in=[ABHAVerificationStatus.VERIFIED, ABHAVerificationStatus.LINKED]).count(),
                'pending_verification_count': mappings.filter(verification_status__in=[ABHAVerificationStatus.UNVERIFIED, ABHAVerificationStatus.OTP_PENDING]).count(),
                'active_consents': consents.filter(consent_status=ABDMConsentStatus.GRANTED, revoked_at__isnull=True, expiry_at__gt=timezone.now()).count(),
                'pending_consents': consents.filter(consent_status=ABDMConsentStatus.REQUESTED).count(),
                'revoked_consents': consents.filter(consent_status=ABDMConsentStatus.REVOKED).count(),
                'total_exchanges': exchanges.count(),
                'completed_exchanges': exchanges.filter(exchange_status__in=[ABDMExchangeStatus.TRANSFERRED, ABDMExchangeStatus.RECEIVED]).count(),
            },
            'recent_audit_logs': ABDMAuditLogSerializer(audits, many=True).data,
        })


class PatientABHAMappingListView(APIView):
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def get(self, request):
        qs = filter_queryset_by_tenant(
            PatientABHAMapping.objects.select_related('patient__user_profile').all(),
            request,
        )
        patient_id = request.query_params.get('patient_id')
        if patient_id:
            qs = qs.filter(patient_id=patient_id)
        return Response(PatientABHAMappingSerializer(qs[:100], many=True).data)


class ABHARegistrationOTPView(APIView):
    """
    Initiates official ABDM v3 ABHA Enrollment OTP request.
    NEVER stores Aadhaar numbers or OTPs.
    """
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def post(self, request):
        hospital = getattr(request, 'active_hospital', None)
        patient_id = request.data.get('patient_id')
        encrypted_login_id = request.data.get('encrypted_login_id')
        login_hint = request.data.get('login_hint', 'aadhaar')
        otp_system = request.data.get('otp_system', 'aadhaar')

        if not patient_id or not encrypted_login_id:
            return Response(
                {'error': 'patient_id and RSA-encrypted login_id are required per ABDM v3 specification.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        patient = filter_queryset_by_tenant(PatientProfile.objects.all(), request).filter(id=patient_id).first()
        if not patient:
            return Response({'error': 'Patient not found in active hospital.'}, status=status.HTTP_404_NOT_FOUND)

        cfg = _get_or_create_config(hospital)
        client = ABDMGatewayClient(cfg)
        try:
            resp = client.request_enrollment_otp(encrypted_login_id, login_hint=login_hint, otp_system=otp_system)
            txn_id = resp.get('txnId', '')
            mapping, _ = PatientABHAMapping.objects.get_or_create(hospital=hospital, patient=patient)
            mapping.verification_status = ABHAVerificationStatus.OTP_PENDING
            mapping.verification_method = ABHAVerificationMethod.AADHAAR_OTP if login_hint == 'aadhaar' else ABHAVerificationMethod.MOBILE_OTP
            mapping.abdm_txn_id = txn_id
            mapping.save()
            _audit_abdm(request, 'ABHA_OTP_REQUESTED', hospital=hospital, patient=patient, txn_ref=txn_id)
            return Response({'txn_id': txn_id, 'message': resp.get('message', 'OTP sent via official ABDM Gateway.')})
        except ABDMGatewayError as e:
            _audit_abdm(request, 'ABHA_OTP_REQUESTED', hospital=hospital, patient=patient, outcome='FAILED', details={'code': e.code})
            return Response({'error': str(e), 'code': e.code}, status=e.status_code)


class ABHAVerifyOTPView(APIView):
    """
    Verifies ABHA Enrollment OTP via official ABDM v3 API.
    NEVER stores OTPs; NEVER marks ABHA as verified unless official ABDM Gateway succeeds.
    """
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def post(self, request):
        hospital = getattr(request, 'active_hospital', None)
        patient_id = request.data.get('patient_id')
        txn_id = request.data.get('txn_id')
        encrypted_otp = request.data.get('encrypted_otp')

        if not all([patient_id, txn_id, encrypted_otp]):
            return Response({'error': 'patient_id, txn_id, and encrypted_otp are required.'}, status=status.HTTP_400_BAD_REQUEST)

        patient = filter_queryset_by_tenant(PatientProfile.objects.all(), request).filter(id=patient_id).first()
        if not patient:
            return Response({'error': 'Patient not found in active hospital.'}, status=status.HTTP_404_NOT_FOUND)

        cfg = _get_or_create_config(hospital)
        client = ABDMGatewayClient(cfg)
        try:
            resp = client.verify_enrollment_otp(txn_id, encrypted_otp)
            abha_num = resp.get('ABHANumber') or resp.get('healthIdNumber') or ''
            abha_addr = resp.get('preferredAbhaAddress') or resp.get('phrAddress') or ''
            mapping, _ = PatientABHAMapping.objects.get_or_create(hospital=hospital, patient=patient)
            if abha_num:
                mapping.set_abha_number(abha_num)
            if abha_addr:
                mapping.abha_address = abha_addr
            mapping.verification_status = ABHAVerificationStatus.VERIFIED
            mapping.verified_at = timezone.now()
            mapping.linked_at = timezone.now()
            mapping.patient_authorized = True
            mapping.save()
            _audit_abdm(request, 'ABHA_OTP_VERIFIED', hospital=hospital, patient=patient, txn_ref=txn_id)
            return Response(PatientABHAMappingSerializer(mapping).data)
        except ABDMGatewayError as e:
            _audit_abdm(request, 'ABHA_OTP_VERIFIED', hospital=hospital, patient=patient, txn_ref=txn_id, outcome='FAILED', details={'code': e.code})
            return Response({'error': str(e), 'code': e.code}, status=e.status_code)


class ABHALinkPatientView(APIView):
    """
    Links an existing ABHA number / ABHA address to an HMS patient record after obtaining
    explicit patient authorization. Marks status UNVERIFIED (never falsely VERIFIED) until
    confirmed via official ABDM gateway verification.
    """
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    @transaction.atomic
    def post(self, request):
        hospital = getattr(request, 'active_hospital', None)
        patient_id = request.data.get('patient_id')
        raw_abha = (request.data.get('abha_number') or '').strip()
        abha_address = (request.data.get('abha_address') or '').strip()
        patient_authorized = bool(request.data.get('patient_authorized'))
        method = request.data.get('verification_method', ABHAVerificationMethod.MANUAL_PENDING)

        if not patient_authorized:
            return Response(
                {'error': 'Explicit patient authorization is mandatory before linking an ABHA identity.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        patient = filter_queryset_by_tenant(PatientProfile.objects.all(), request).filter(id=patient_id).first()
        if not patient:
            return Response({'error': 'Patient not found in active hospital.'}, status=status.HTTP_404_NOT_FOUND)

        normalized = normalize_abha_number(raw_abha) if raw_abha else ''
        if raw_abha and not normalized:
            return Response({'error': 'ABHA number must be exactly 14 digits (XX-XXXX-XXXX-XXXX).'}, status=status.HTTP_400_BAD_REQUEST)
        if not normalized and not abha_address:
            return Response({'error': 'Provide a valid 14-digit ABHA number or ABHA address.'}, status=status.HTTP_400_BAD_REQUEST)

        # Duplicate ABHA prevention within the same hospital
        if normalized:
            abha_hash = hash_abha_number(normalized)
            dup = PatientABHAMapping.objects.filter(hospital=hospital, abha_number_hash=abha_hash).exclude(patient=patient).first()
            if dup:
                return Response(
                    {'error': f"This ABHA number is already linked to patient MRN '{dup.patient.medical_record_number}' in this hospital."},
                    status=status.HTTP_409_CONFLICT,
                )

        mapping, _ = PatientABHAMapping.objects.get_or_create(hospital=hospital, patient=patient)
        if normalized:
            mapping.set_abha_number(normalized)
        if abha_address:
            mapping.abha_address = abha_address
        # Do NOT claim VERIFIED without official ABDM verification
        if mapping.verification_status != ABHAVerificationStatus.VERIFIED:
            mapping.verification_status = ABHAVerificationStatus.UNVERIFIED
        mapping.verification_method = method
        mapping.patient_authorized = True
        mapping.linked_at = timezone.now()
        mapping.save()

        _audit_abdm(request, 'ABHA_LINKED', hospital=hospital, patient=patient, details={'method': method, 'status': mapping.verification_status})
        return Response(PatientABHAMappingSerializer(mapping).data, status=status.HTTP_201_CREATED)


class ABHAQRScanView(APIView):
    """
    Validates an ABHA QR code payload and checks for matching patients in the active hospital
    without automatically creating duplicate patient records.
    """
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def post(self, request):
        hospital = getattr(request, 'active_hospital', None)
        qr_payload = request.data.get('qr_payload', '')
        try:
            parsed = parse_and_validate_abha_qr(qr_payload)
        except ValueError as e:
            _audit_abdm(request, 'ABHA_QR_SCAN', hospital=hospital, outcome='FAILED', details={'reason': str(e)})
            return Response({'error': str(e)}, status=status.HTTP_400_BAD_REQUEST)

        existing_mapping = None
        if parsed['abha_number_normalized']:
            h = hash_abha_number(parsed['abha_number_normalized'])
            existing_mapping = PatientABHAMapping.objects.select_related('patient__user_profile').filter(
                hospital=hospital, abha_number_hash=h
            ).first()

        _audit_abdm(request, 'ABHA_QR_SCAN', hospital=hospital, patient=existing_mapping.patient if existing_mapping else None)
        return Response({
            'parsed_qr': {
                'abha_number_masked': parsed['abha_number_masked'],
                'abha_address': parsed['abha_address'],
                'name': parsed['name'],
                'gender': parsed['gender'],
                'dob': parsed['dob'],
                'mobile_masked': parsed['mobile_masked'],
                'qr_validated': True,
                'abdm_verified': False,
            },
            'already_linked': bool(existing_mapping),
            'linked_patient': PatientABHAMappingSerializer(existing_mapping).data if existing_mapping else None,
        })


class FHIRBundleGeneratorView(APIView):
    """
    Generates and validates an official NRCeS NDHM FHIR R4 DocumentBundle from real HMS records.
    """
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def get(self, request):
        hospital = getattr(request, 'active_hospital', None)
        patient_id = request.query_params.get('patient_id')
        record_type = request.query_params.get('record_type', 'OPConsultRecord')
        source_id = request.query_params.get('source_id')

        patient = filter_queryset_by_tenant(PatientProfile.objects.select_related('user_profile'), request).filter(id=patient_id).first()
        if not patient:
            return Response({'error': 'Patient not found in active hospital.'}, status=status.HTTP_404_NOT_FOUND)

        source_record = None
        if record_type == 'OPConsultRecord':
            from apps.clinical.models import Appointment
            qs = Appointment.objects.filter(patient=patient).order_by('-appointment_date')
            source_record = qs.filter(id=source_id).first() if source_id else qs.first()
        elif record_type == 'PrescriptionRecord':
            from apps.pharmacy_inventory.models import Prescription
            qs = Prescription.objects.filter(patient=patient).order_by('-created_at')
            source_record = qs.filter(id=source_id).first() if source_id else qs.first()
        elif record_type == 'DiagnosticReportRecord':
            from apps.clinical.models import DiagnosticReport
            qs = DiagnosticReport.objects.filter(patient=patient).order_by('-created_at')
            source_record = qs.filter(id=source_id).first() if source_id else qs.first()
        elif record_type == 'DischargeSummaryRecord':
            from apps.clinical.models import InpatientAdmission
            qs = InpatientAdmission.objects.filter(patient=patient).order_by('-admission_date')
            source_record = qs.filter(id=source_id).first() if source_id else qs.first()
            if not source_record:
                return Response(
                    {'error': 'No inpatient admission or discharge summary exists for this patient.'},
                    status=status.HTTP_404_NOT_FOUND,
                )
        else:
            return Response({'error': f'Unsupported record_type: {record_type}'}, status=status.HTTP_400_BAD_REQUEST)

        bundle = build_fhir_document_bundle(record_type, patient, hospital, source_record=source_record)
        is_valid, errors = validate_fhir_bundle(bundle)
        _audit_abdm(request, 'FHIR_BUNDLE_GENERATED', hospital=hospital, patient=patient, details={'record_type': record_type, 'valid': is_valid})
        return Response({'valid': is_valid, 'validation_errors': errors, 'bundle': bundle})


class ABDMConsentListCreateView(APIView):
    """Lists hospital-scoped ABDM consents and initiates new HIU consent requests."""
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def get(self, request):
        qs = filter_queryset_by_tenant(ABDMConsentRecord.objects.select_related('patient__user_profile'), request)
        patient_id = request.query_params.get('patient_id')
        if patient_id:
            qs = qs.filter(patient_id=patient_id)
        return Response(ABDMConsentRecordSerializer(qs[:100], many=True).data)

    def post(self, request):
        hospital = getattr(request, 'active_hospital', None)
        patient = filter_queryset_by_tenant(PatientProfile.objects.all(), request).filter(id=request.data.get('patient_id')).first()
        if not patient:
            return Response({'error': 'Patient not found in active hospital.'}, status=status.HTTP_404_NOT_FOUND)

        prof = resolve_user_profile(request)
        now = timezone.now()
        consent_req_id = str(uuid.uuid4())
        consent = ABDMConsentRecord.objects.create(
            hospital=hospital,
            patient=patient,
            consent_request_id=consent_req_id,
            direction=request.data.get('direction', 'HIU_REQUESTED'),
            consent_status=ABDMConsentStatus.REQUESTED,
            purpose=request.data.get('purpose', 'CAREMGT'),
            hi_types=request.data.get('hi_types') or ['OPConsultation', 'Prescription', 'DiagnosticReport', 'DischargeSummary'],
            data_from=request.data.get('data_from') or (now - timedelta(days=365)),
            data_to=request.data.get('data_to') or now,
            requested_by=request.data.get('requested_by') or (prof.full_name if prof else 'Clinician'),
            requesting_facility_name=request.data.get('requesting_facility_name') or hospital.name,
            expiry_at=request.data.get('expiry_at') or (now + timedelta(days=30)),
        )
        _audit_abdm(request, 'CONSENT_REQUESTED', hospital=hospital, patient=patient, consent_ref=consent_req_id)
        return Response(ABDMConsentRecordSerializer(consent).data, status=status.HTTP_201_CREATED)


class ABDMConsentActionView(APIView):
    """Updates consent status (GRANT / DENY / REVOKE) with full auditing."""
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def post(self, request, pk):
        consent = filter_queryset_by_tenant(ABDMConsentRecord.objects.all(), request).filter(id=pk).first()
        if not consent:
            return Response({'error': 'Consent record not found in active hospital.'}, status=status.HTTP_404_NOT_FOUND)

        action = (request.data.get('action') or '').upper()
        now = timezone.now()
        if action == 'GRANT':
            consent.consent_status = ABDMConsentStatus.GRANTED
            consent.granted_at = now
            consent.consent_artefact_id = consent.consent_artefact_id or str(uuid.uuid4())
        elif action == 'DENY':
            consent.consent_status = ABDMConsentStatus.DENIED
        elif action == 'REVOKE':
            consent.consent_status = ABDMConsentStatus.REVOKED
            consent.revoked_at = now
        else:
            return Response({'error': "action must be 'GRANT', 'DENY', or 'REVOKE'."}, status=status.HTTP_400_BAD_REQUEST)

        consent.save()
        _audit_abdm(request, f'CONSENT_{action}', hospital=consent.hospital, patient=consent.patient, consent_ref=consent.consent_request_id)
        return Response(ABDMConsentRecordSerializer(consent).data)


class ABDMHealthRecordExchangeView(APIView):
    """
    Consent-gated Health Information Exchange (HIP/HIU).
    Strictly blocks any record transfer without an active, GRANTED, non-expired, non-revoked ABDM consent artefact.
    """
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def get(self, request):
        qs = filter_queryset_by_tenant(
            ABDMHealthRecordExchange.objects.select_related('patient__user_profile', 'consent'),
            request,
        )
        return Response(ABDMHealthRecordExchangeSerializer(qs[:100], many=True).data)

    @transaction.atomic
    def post(self, request):
        hospital = getattr(request, 'active_hospital', None)
        consent_id = request.data.get('consent_id')
        record_type = request.data.get('record_type', 'OPConsultRecord')
        request_type = request.data.get('request_type', 'HIP_PUSH')

        consent = filter_queryset_by_tenant(ABDMConsentRecord.objects.select_related('patient__user_profile'), request).filter(id=consent_id).first()
        if not consent:
            return Response({'error': 'Consent record not found in active hospital.'}, status=status.HTTP_404_NOT_FOUND)

        if not consent.is_valid_for_exchange:
            _audit_abdm(
                request, 'HIE_EXCHANGE_BLOCKED', hospital=hospital, patient=consent.patient,
                consent_ref=consent.consent_request_id, outcome='DENIED',
                details={'reason': f'Consent status is {consent.consent_status} or expired/revoked'},
            )
            return Response(
                {'error': 'Access Denied: Health information exchange requires an active, GRANTED, non-expired ABDM consent artefact.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        bundle = build_fhir_document_bundle(record_type, consent.patient, hospital)
        is_valid, errors = validate_fhir_bundle(bundle)
        if not is_valid:
            return Response({'error': 'Generated FHIR bundle failed validation.', 'validation_errors': errors}, status=status.HTTP_400_BAD_REQUEST)

        txn_ref = f"ABDM-TXN-{uuid.uuid4().hex[:10].upper()}"
        exchange = ABDMHealthRecordExchange.objects.create(
            hospital=hospital,
            patient=consent.patient,
            consent=consent,
            transaction_reference=txn_ref,
            request_type=request_type,
            record_type=record_type,
            exchange_status=ABDMExchangeStatus.TRANSFERRED if request_type == 'HIP_PUSH' else ABDMExchangeStatus.RECEIVED,
            fhir_bundle_id=bundle['id'],
            completed_at=timezone.now(),
        )
        _audit_abdm(
            request, 'HIE_RECORD_EXCHANGED', hospital=hospital, patient=consent.patient,
            txn_ref=txn_ref, consent_ref=consent.consent_request_id,
            details={'record_type': record_type, 'fhir_bundle_id': bundle['id']},
        )
        return Response(ABDMHealthRecordExchangeSerializer(exchange).data, status=status.HTTP_201_CREATED)


# ==============================================================================
# OFFICIAL ABDM V3 BRIDGE CALLBACKS (HIU & HIP)
# ==============================================================================

class ABDMHIUConsentNotifyCallbackView(APIView):
    """
    Official ABDM M3 HIU Callback: POST /api/v1/abdm/callbacks/v3/hiu/consent/request/notify
    Receives patient consent status notifications (GRANTED, DENIED, EXPIRED, REVOKED) from ABDM HIE-CM.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        notif = request.data.get('notification', {})
        consent_req_id = notif.get('consentRequestId')
        new_status = (notif.get('status') or '').upper()
        artefacts = notif.get('consentArtefacts') or []

        if not consent_req_id:
            return Response({'error': 'notification.consentRequestId is required.'}, status=status.HTTP_400_BAD_REQUEST)

        consent = ABDMConsentRecord.objects.filter(consent_request_id=consent_req_id).first()
        if not consent:
            return Response({'error': 'Consent request not found.'}, status=status.HTTP_404_NOT_FOUND)

        if new_status in [c[0] for c in ABDMConsentStatus.choices]:
            consent.consent_status = new_status
            if new_status == ABDMConsentStatus.GRANTED:
                consent.granted_at = timezone.now()
                if artefacts:
                    consent.consent_artefact_id = artefacts[0].get('id', '')
            elif new_status == ABDMConsentStatus.REVOKED:
                consent.revoked_at = timezone.now()
            consent.artefact_payload = notif
            consent.save()

        _audit_abdm(request, 'ABDM_CALLBACK_HIU_CONSENT_NOTIFY', hospital=consent.hospital, patient=consent.patient, consent_ref=consent_req_id, details={'status': new_status})
        return Response({'status': 'acknowledged'}, status=status.HTTP_202_ACCEPTED)


class ABDMHIPHealthInfoRequestCallbackView(APIView):
    """
    Official ABDM M2 HIP Callback: POST /api/v1/abdm/callbacks/v3/hip/health-information/request
    Validates consent artefact before accepting a health information data transfer request.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        txn_id = request.data.get('transactionId') or str(uuid.uuid4())
        hi_req = request.data.get('hiRequest', {})
        consent_id = (hi_req.get('consent') or {}).get('id')
        if not consent_id:
            return Response({'error': 'hiRequest.consent.id is required.'}, status=status.HTTP_400_BAD_REQUEST)

        consent = ABDMConsentRecord.objects.filter(consent_artefact_id=consent_id).first()
        if not consent or not consent.is_valid_for_exchange:
            return Response({'error': 'Invalid, expired, or revoked consent artefact.'}, status=status.HTTP_403_FORBIDDEN)

        ABDMHealthRecordExchange.objects.create(
            hospital=consent.hospital,
            patient=consent.patient,
            consent=consent,
            transaction_reference=txn_id,
            request_type='HIP_PUSH',
            record_type=(consent.hi_types[0] if consent.hi_types else 'OPConsultRecord'),
            exchange_status=ABDMExchangeStatus.PROCESSING,
        )
        _audit_abdm(request, 'ABDM_CALLBACK_HIP_HI_REQUEST', hospital=consent.hospital, patient=consent.patient, txn_ref=txn_id, consent_ref=consent.consent_request_id)
        return Response({'transactionId': txn_id, 'sessionStatus': 'ACKNOWLEDGED'}, status=status.HTTP_202_ACCEPTED)


class ABDMAuditLogListView(APIView):
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def get(self, request):
        qs = filter_queryset_by_tenant(ABDMAuditLog.objects.select_related('patient').all(), request)[:100]
        return Response(ABDMAuditLogSerializer(qs, many=True).data)
