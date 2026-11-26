import uuid
from datetime import date, timedelta
from decimal import Decimal
from django.utils import timezone
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated

from apps.authentication.models import PatientProfile, RoleEnum
from apps.authentication.permissions import resolve_user_profile
from apps.core.tenant_queryset import filter_queryset_by_tenant
from apps.abdm.models import (
    PMJAYBeneficiaryClaim,
    PMJAYEligibilityStatus,
    PMJAYClaimStatus,
    DHIS2SubmissionLog,
)

# Official Ayushman Bharat PM-JAY Health Benefit Packages (HBP 2.2) Reference Catalog
PMJAY_HBP_PACKAGES = [
    {'code': 'SG001A', 'name': 'Laparoscopic Appendectomy', 'specialty': 'General Surgery', 'rate': 18000.00},
    {'code': 'SG014B', 'name': 'Laparoscopic Cholecystectomy', 'specialty': 'General Surgery', 'rate': 22800.00},
    {'code': 'MC001A', 'name': 'Coronary Angioplasty (PTCA) - Single Stent', 'specialty': 'Cardiology', 'rate': 65000.00},
    {'code': 'MC009C', 'name': 'CABG (Coronary Artery Bypass Grafting)', 'specialty': 'Cardiothoracic Surgery', 'rate': 125000.00},
    {'code': 'OR004A', 'name': 'Total Knee Replacement (Unilateral)', 'specialty': 'Orthopedics', 'rate': 80000.00},
    {'code': 'OB002A', 'name': 'Caesarean Section Delivery (LSCS)', 'specialty': 'Obstetrics & Gynaecology', 'rate': 11500.00},
    {'code': 'OP001A', 'name': 'Phacoemulsification Cataract Surgery with IOL', 'specialty': 'Ophthalmology', 'rate': 10000.00},
    {'code': 'MD012A', 'name': 'Hemodialysis (Per Session)', 'specialty': 'Nephrology', 'rate': 1650.00},
    {'code': 'MD001A', 'name': 'Acute Medical Management — ICU Care (Per Day)', 'specialty': 'General Medicine', 'rate': 5400.00},
    {'code': 'ON003A', 'name': 'Chemotherapy — Day Care Cycle', 'specialty': 'Medical Oncology', 'rate': 12000.00},
]

PMJAY_ALLOWED_ROLES = {
    RoleEnum.PLATFORM_SUPER_ADMIN,
    RoleEnum.SUPER_ADMIN,
    RoleEnum.HOSPITAL_ADMIN,
    RoleEnum.BRANCH_MANAGER,
    RoleEnum.INSURANCE_COORDINATOR,
    RoleEnum.BILLING_EXECUTIVE,
    RoleEnum.FINANCE_MANAGER,
}

DHIS2_ALLOWED_ROLES = {
    RoleEnum.PLATFORM_SUPER_ADMIN,
    RoleEnum.SUPER_ADMIN,
    RoleEnum.HOSPITAL_ADMIN,
    RoleEnum.BRANCH_MANAGER,
    RoleEnum.MEDICAL_DIRECTOR,
    RoleEnum.AUDITOR,
}


def _effective_role(request):
    if getattr(request.user, 'is_superuser', False) or getattr(request, 'is_platform_super_admin', False):
        return RoleEnum.PLATFORM_SUPER_ADMIN
    active_m = getattr(request, 'active_membership', None)
    if active_m and active_m.role:
        return active_m.role.name
    prof = resolve_user_profile(request)
    return prof.role.name if (prof and prof.role) else None


def _serialize_pmjay_claim(c: PMJAYBeneficiaryClaim):
    return {
        'id': str(c.id),
        'patient_id': str(c.patient_id),
        'patient_name': c.patient.user_profile.full_name,
        'patient_mrn': c.patient.medical_record_number,
        'pmjay_id': c.pmjay_id,
        'family_id': c.family_id,
        'eligibility_status': c.eligibility_status,
        'package_code': c.package_code,
        'package_name': c.package_name,
        'specialty': c.specialty,
        'package_rate': float(c.package_rate),
        'patient_payable': 0.00,  # PM-JAY is 100% cashless for verified beneficiaries up to ₹5 Lakh
        'preauth_number': c.preauth_number,
        'claim_number': c.claim_number,
        'claim_status': c.claim_status,
        'approved_amount': float(c.approved_amount),
        'settled_amount': float(c.settled_amount),
        'clinical_notes': c.clinical_notes,
        'created_by_email': c.created_by_email,
        'created_at': c.created_at.isoformat(),
    }


class PMJAYPackageCatalogView(APIView):
    """Returns standard Ayushman Bharat PM-JAY HBP 2.2 surgical & medical package rates."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        return Response(PMJAY_HBP_PACKAGES, status=status.HTTP_200_OK)


class PMJAYClaimListCreateView(APIView):
    """Lists or creates hospital-scoped Ayushman Bharat PM-JAY cashless pre-auth & claim records."""
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if _effective_role(request) not in PMJAY_ALLOWED_ROLES:
            return Response({'error': 'Unauthorized for PM-JAY Claims.'}, status=status.HTTP_403_FORBIDDEN)

        qs = filter_queryset_by_tenant(
            PMJAYBeneficiaryClaim.objects.select_related('patient__user_profile').all(),
            request,
        )
        status_param = request.query_params.get('status')
        if status_param and status_param != 'ALL':
            qs = qs.filter(claim_status=status_param)

        items = [_serialize_pmjay_claim(c) for c in qs]
        summary = {
            'total_beneficiaries': len(items),
            'preauth_approved_count': sum(1 for i in items if i['claim_status'] in ['PREAUTH_APPROVED', 'TREATMENT_IN_PROGRESS', 'CLAIM_SUBMITTED', 'SETTLED']),
            'settled_count': sum(1 for i in items if i['claim_status'] == 'SETTLED'),
            'total_package_value': sum(i['package_rate'] for i in items),
            'total_settled_amount': sum(i['settled_amount'] for i in items),
        }
        return Response({'summary': summary, 'results': items}, status=status.HTTP_200_OK)

    def post(self, request):
        role = _effective_role(request)
        if role not in PMJAY_ALLOWED_ROLES or role in [RoleEnum.BRANCH_MANAGER]:
            return Response({'error': 'Unauthorized to create PM-JAY pre-authorization.'}, status=status.HTTP_403_FORBIDDEN)

        hospital = getattr(request, 'active_hospital', None)
        if not hospital:
            return Response({'error': 'Active hospital tenant required.'}, status=status.HTTP_400_BAD_REQUEST)

        patient_id = request.data.get('patient_id')
        pmjay_id = (request.data.get('pmjay_id') or '').strip().upper()
        package_code = (request.data.get('package_code') or '').strip().upper()

        if not patient_id or not pmjay_id or not package_code:
            return Response(
                {'error': 'patient_id, pmjay_id, and package_code are required.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        patient = filter_queryset_by_tenant(PatientProfile.objects.all(), request).filter(id=patient_id).first()
        if not patient:
            return Response({'error': 'Patient not found in active hospital.'}, status=status.HTTP_404_NOT_FOUND)

        pkg = next((p for p in PMJAY_HBP_PACKAGES if p['code'] == package_code), None)
        package_name = request.data.get('package_name') or (pkg['name'] if pkg else package_code)
        specialty = request.data.get('specialty') or (pkg['specialty'] if pkg else 'General')
        package_rate = Decimal(str(request.data.get('package_rate') or (pkg['rate'] if pkg else 0)))

        if package_rate > Decimal('500000.00'):
            return Response(
                {'error': 'Package rate exceeds the ₹5,00,000 annual PM-JAY coverage cap.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        prof = resolve_user_profile(request)
        preauth_no = f"PMJAY-PA-{timezone.localdate().strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"

        claim = PMJAYBeneficiaryClaim.objects.create(
            hospital=hospital,
            patient=patient,
            pmjay_id=pmjay_id,
            family_id=(request.data.get('family_id') or '').strip(),
            eligibility_status=request.data.get('eligibility_status') or PMJAYEligibilityStatus.VERIFIED,
            package_code=package_code,
            package_name=package_name,
            specialty=specialty,
            package_rate=package_rate,
            preauth_number=preauth_no,
            claim_status=PMJAYClaimStatus.PREAUTH_SUBMITTED,
            approved_amount=Decimal('0.00'),
            settled_amount=Decimal('0.00'),
            clinical_notes=(request.data.get('clinical_notes') or '').strip(),
            created_by_email=prof.email if prof else (getattr(request.user, 'email', '') or ''),
        )
        return Response(_serialize_pmjay_claim(claim), status=status.HTTP_201_CREATED)


class PMJAYClaimDetailView(APIView):
    """Updates PM-JAY claim lifecycle stage (Pre-Auth Approved -> Claim Submitted -> Settled)."""
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        role = _effective_role(request)
        if role not in PMJAY_ALLOWED_ROLES or role in [RoleEnum.BRANCH_MANAGER]:
            return Response({'error': 'Unauthorized to update PM-JAY claim.'}, status=status.HTTP_403_FORBIDDEN)

        claim = filter_queryset_by_tenant(
            PMJAYBeneficiaryClaim.objects.select_related('patient__user_profile').all(),
            request,
        ).filter(id=pk).first()
        if not claim:
            return Response({'error': 'PM-JAY claim not found in active hospital.'}, status=status.HTTP_404_NOT_FOUND)

        new_status = request.data.get('claim_status')
        if new_status and new_status in PMJAYClaimStatus.values:
            claim.claim_status = new_status
            if new_status == PMJAYClaimStatus.PREAUTH_APPROVED and claim.approved_amount == 0:
                claim.approved_amount = claim.package_rate
            if new_status == PMJAYClaimStatus.CLAIM_SUBMITTED and not claim.claim_number:
                claim.claim_number = f"PMJAY-CLM-{timezone.localdate().strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
            if new_status == PMJAYClaimStatus.SETTLED:
                if not claim.claim_number:
                    claim.claim_number = f"PMJAY-CLM-{timezone.localdate().strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
                claim.settled_amount = Decimal(str(request.data.get('settled_amount') or claim.approved_amount or claim.package_rate))

        if 'approved_amount' in request.data and request.data['approved_amount'] is not None:
            claim.approved_amount = Decimal(str(request.data['approved_amount']))
        if 'settled_amount' in request.data and request.data['settled_amount'] is not None:
            claim.settled_amount = Decimal(str(request.data['settled_amount']))
        if 'clinical_notes' in request.data:
            claim.clinical_notes = request.data.get('clinical_notes') or ''

        claim.save()
        return Response(_serialize_pmjay_claim(claim), status=status.HTTP_200_OK)


class DHIS2AggregateReportView(APIView):
    """
    Computes strictly anonymized hospital public-health aggregate metrics in official
    DHIS2 dataValueSets JSON format for District/State Health Information Systems.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if _effective_role(request) not in DHIS2_ALLOWED_ROLES:
            return Response({'error': 'Unauthorized for DHIS2 Public Health Reporting.'}, status=status.HTTP_403_FORBIDDEN)

        hospital = getattr(request, 'active_hospital', None)
        if not hospital:
            return Response({'error': 'Active hospital tenant required.'}, status=status.HTTP_400_BAD_REQUEST)

        today = timezone.localdate()
        from_str = request.query_params.get('from_date') or today.replace(day=1).isoformat()
        to_str = request.query_params.get('to_date') or today.isoformat()

        from apps.clinical.models import (
            Appointment,
            EmergencyEncounter,
            InpatientAdmission,
            LabOrder,
            RadiologyOrder,
        )

        opd_qs = filter_queryset_by_tenant(Appointment.objects.select_related('patient').all(), request).filter(
            appointment_date__range=[from_str, to_str]
        )
        total_opd = opd_qs.count()
        completed_opd = opd_qs.filter(status='COMPLETED').count()
        opd_male = opd_qs.filter(patient__gender='MALE').count()
        opd_female = opd_qs.filter(patient__gender='FEMALE').count()

        er_count = filter_queryset_by_tenant(EmergencyEncounter.objects.all(), request).filter(
            arrival_time__date__range=[from_str, to_str]
        ).count()
        ipd_count = filter_queryset_by_tenant(InpatientAdmission.objects.all(), request).filter(
            admission_date__date__range=[from_str, to_str]
        ).count()
        lab_count = filter_queryset_by_tenant(LabOrder.objects.all(), request).filter(
            created_at__date__range=[from_str, to_str]
        ).count()
        rad_count = filter_queryset_by_tenant(RadiologyOrder.objects.all(), request).filter(
            created_at__date__range=[from_str, to_str]
        ).count()
        new_patients = filter_queryset_by_tenant(PatientProfile.objects.all(), request).filter(
            created_at__date__range=[from_str, to_str]
        ).count()

        period_code = from_str[:7].replace('-', '')  # Standard DHIS2 monthly period YYYYMM
        org_unit = f"HFR-{hospital.code}"

        indicators = [
            {'dataElement': 'DE_OPD_TOTAL', 'name': 'Total OPD Consultations', 'category': 'Outpatient', 'value': total_opd},
            {'dataElement': 'DE_OPD_COMPLETED', 'name': 'Completed OPD Consultations', 'category': 'Outpatient', 'value': completed_opd},
            {'dataElement': 'DE_OPD_MALE', 'name': 'OPD Visits — Male', 'category': 'Demographics', 'value': opd_male},
            {'dataElement': 'DE_OPD_FEMALE', 'name': 'OPD Visits — Female', 'category': 'Demographics', 'value': opd_female},
            {'dataElement': 'DE_ER_CASES', 'name': 'Emergency & Casualty Cases', 'category': 'Emergency', 'value': er_count},
            {'dataElement': 'DE_IPD_ADMISSIONS', 'name': 'Inpatient Admissions (IPD)', 'category': 'Inpatient', 'value': ipd_count},
            {'dataElement': 'DE_LAB_ORDERS', 'name': 'Laboratory Diagnostic Orders', 'category': 'Diagnostics', 'value': lab_count},
            {'dataElement': 'DE_RAD_ORDERS', 'name': 'Radiology / Imaging Orders', 'category': 'Diagnostics', 'value': rad_count},
            {'dataElement': 'DE_NEW_PATIENTS', 'name': 'New Patient Registrations', 'category': 'Census', 'value': new_patients},
        ]

        dhis2_payload = {
            'dataSet': 'HMS_MONTHLY_PUBLIC_HEALTH',
            'completeDate': today.isoformat(),
            'period': period_code,
            'orgUnit': org_unit,
            'dataValues': [
                {'dataElement': ind['dataElement'], 'value': str(ind['value'])}
                for ind in indicators
            ],
        }

        recent_logs = [
            {
                'id': str(log.id),
                'period': log.period,
                'org_unit_id': log.org_unit_id,
                'submission_mode': log.submission_mode,
                'status': log.status,
                'submitted_by_email': log.submitted_by_email,
                'created_at': log.created_at.isoformat(),
            }
            for log in filter_queryset_by_tenant(DHIS2SubmissionLog.objects.all(), request)[:10]
        ]

        return Response(
            {
                'hospital_name': hospital.name,
                'hospital_code': hospital.code,
                'from_date': from_str,
                'to_date': to_str,
                'period': period_code,
                'org_unit_id': org_unit,
                'indicators': indicators,
                'dhis2_payload': dhis2_payload,
                'recent_submissions': recent_logs,
            },
            status=status.HTTP_200_OK,
        )


class DHIS2SubmissionCreateView(APIView):
    """Records an official DHIS2 JSON/CSV export or API push submission in the hospital audit log."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        if _effective_role(request) not in DHIS2_ALLOWED_ROLES:
            return Response({'error': 'Unauthorized for DHIS2 submission.'}, status=status.HTTP_403_FORBIDDEN)

        hospital = getattr(request, 'active_hospital', None)
        if not hospital:
            return Response({'error': 'Active hospital tenant required.'}, status=status.HTTP_400_BAD_REQUEST)

        prof = resolve_user_profile(request)
        mode = request.data.get('submission_mode') or 'EXPORT_JSON'
        payload_json = request.data.get('payload_json') or {}
        period = request.data.get('period') or timezone.localdate().strftime('%Y%m')
        org_unit_id = request.data.get('org_unit_id') or f"HFR-{hospital.code}"

        log = DHIS2SubmissionLog.objects.create(
            hospital=hospital,
            period=period,
            org_unit_id=org_unit_id,
            submission_mode=mode,
            status='SUBMITTED' if mode == 'API_PUSH' else 'GENERATED',
            summary_metrics=request.data.get('summary_metrics') or {},
            payload_json=payload_json,
            submitted_by_email=prof.email if prof else (getattr(request.user, 'email', '') or ''),
        )
        return Response(
            {
                'id': str(log.id),
                'period': log.period,
                'org_unit_id': log.org_unit_id,
                'submission_mode': log.submission_mode,
                'status': log.status,
                'submitted_by_email': log.submitted_by_email,
                'created_at': log.created_at.isoformat(),
            },
            status=status.HTTP_201_CREATED,
        )
