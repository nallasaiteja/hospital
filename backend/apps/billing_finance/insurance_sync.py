import uuid
from decimal import Decimal
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import status, views
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.authentication.models import PatientProfile
from apps.authentication.permissions import IsStaffMember
from apps.authentication.utils import get_staff_profile, get_user_profile
from .models import (
    ClaimSettlement,
    ClaimStatus,
    ClaimType,
    CoverageStatus,
    InsuranceClaim,
    InsuranceProvider,
    OrganizationType,
    PatientInsuranceCoverage,
    PreAuthStatus,
    PreAuthorizationRequest,
)
from .serializers import (
    ClaimSettlementSerializer,
    InsuranceClaimSerializer,
    InsuranceProviderSerializer,
    PatientInsuranceCoverageSerializer,
    PreAuthorizationRequestSerializer,
)


def sync_patient_insurance_to_coverage(patient, provider_name, policy_number='', sum_insured=Decimal('500000.00')):
    """
    Synchronizes insurance details entered during IPD Admission or Patient Registration
    directly into the Insurance Coordinator's InsuranceProvider & PatientInsuranceCoverage registry
    so insured patients immediately appear in the Insurance Desk for Pre-Auth & Claims.
    """
    if not patient:
        return None
    prov_name = (provider_name or '').strip()
    pol_num = (policy_number or '').strip()
    if not prov_name and not pol_num:
        return None

    prov_name = prov_name or 'General Health Insurer'
    pol_num = pol_num or f"POL-{patient.medical_record_number}"

    # Match existing provider case-insensitively or create a new active provider
    provider = InsuranceProvider.objects.filter(name__iexact=prov_name).first()
    if not provider:
        is_govt = any(k in prov_name.lower() for k in ('pm-jay', 'pmjay', 'ayushman', 'aarogyasri', 'cghs', 'echs', 'esic'))
        code_base = ''.join(ch for ch in prov_name.upper() if ch.isalnum())[:8] or 'INS'
        code = f"{code_base}-{uuid.uuid4().hex[:4].upper()}"
        provider = InsuranceProvider.objects.create(
            hospital=getattr(patient, 'hospital', None),
            name=prov_name,
            code=code,
            org_type=OrganizationType.GOVERNMENT_SCHEME if is_govt else OrganizationType.TPA,
            contact_person='TPA Desk',
            phone='1800-000-0000',
            is_active=True,
        )

    existing = PatientInsuranceCoverage.objects.filter(
        patient=patient,
        policy_number=pol_num,
    ).first()
    if existing:
        if not existing.provider_id:
            existing.provider = provider
            existing.save(update_fields=['provider'])
        return existing

    full_name = patient.user_profile.full_name if getattr(patient, 'user_profile', None) else 'Insured Patient'
    return PatientInsuranceCoverage.objects.create(
        hospital=getattr(patient, 'hospital', None),
        patient=patient,
        provider=provider,
        policy_number=pol_num,
        insured_person_name=full_name,
        relation_to_patient='SELF',
        sum_insured=sum_insured,
        status=CoverageStatus.ACTIVE,
        is_verified=False,
    )


class InsuranceHubSummaryView(views.APIView):
    """
    GET /api/v1/billing-finance/insurance-hub/summary/
    Unified Insurance Coordinator Desk API:
      - Auto-syncs any IPD Admissions / Patients with insurance_provider into PatientInsuranceCoverage
      - Returns live IPD Insured Admissions (with admission #, bed, invoice total/balance, pre-auth & claim status)
      - Returns Patient Policies, Providers, Pre-Authorizations, Claims, Settlements & Analytics KPIs.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    def get(self, request):
        user_prof = get_user_profile(request.user)
        staff = get_staff_profile(request.user)
        hospital = getattr(user_prof, 'hospital', None) or (getattr(staff, 'hospital', None) if staff else None)
        is_super = bool(
            getattr(request.user, 'is_superuser', False)
            or (user_prof and user_prof.role and user_prof.role.name in ('SUPER_ADMIN', 'PLATFORM_SUPER_ADMIN'))
        )

        # 1. Backfill / auto-sync any IPD Admission or PatientProfile with insurance details
        from apps.clinical.models import InpatientAdmission
        adm_qs = InpatientAdmission.objects.select_related(
            'patient__user_profile', 'bed__ward', 'admitting_doctor__user_profile', 'invoice', 'branch'
        ).order_by('-admission_date')
        if not is_super and hospital:
            adm_qs = adm_qs.filter(Q(hospital=hospital) | Q(branch__hospital=hospital) | Q(hospital__isnull=True))

        # Auto-sync any admission carrying insurance_provider / patient.insurance_provider
        insured_admissions_raw = list(
            adm_qs.filter(
                Q(insurance_provider__gt='')
                | Q(insurance_policy_number__gt='')
                | Q(patient__insurance_provider__gt='')
                | Q(patient__insurance_policy_number__gt='')
                | Q(patient__insurance_coverages__isnull=False)
            ).distinct()[:100]
        )

        for adm in insured_admissions_raw:
            prov_text = (adm.insurance_provider or adm.patient.insurance_provider or '').strip()
            pol_text = (adm.insurance_policy_number or adm.patient.insurance_policy_number or '').strip()
            if prov_text or pol_text:
                try:
                    sync_patient_insurance_to_coverage(adm.patient, prov_text, pol_text)
                except Exception:
                    pass

        # Also backfill any registered patient with insurance_provider set
        pat_ins_qs = PatientProfile.objects.select_related('user_profile').filter(
            Q(insurance_provider__gt='') | Q(insurance_policy_number__gt='')
        )
        if not is_super and hospital:
            pat_ins_qs = pat_ins_qs.filter(Q(hospital=hospital) | Q(hospital__isnull=True))
        for pt in pat_ins_qs[:100]:
            try:
                sync_patient_insurance_to_coverage(pt, pt.insurance_provider, pt.insurance_policy_number)
            except Exception:
                pass

        # 2. Fetch core datasets
        cov_qs = PatientInsuranceCoverage.objects.select_related(
            'patient__user_profile', 'provider', 'corporate_customer', 'verified_by__user_profile'
        ).order_by('-created_at')
        pa_qs = PreAuthorizationRequest.objects.select_related(
            'patient__user_profile', 'coverage__provider', 'admission', 'invoice',
            'requested_by__user_profile', 'processed_by__user_profile'
        ).order_by('-created_at')
        clm_qs = InsuranceClaim.objects.select_related(
            'patient__user_profile', 'invoice', 'provider', 'corporate_customer',
            'coverage', 'pre_auth', 'assigned_staff__user_profile'
        ).order_by('-created_at')
        stl_qs = ClaimSettlement.objects.select_related(
            'claim__patient__user_profile', 'claim__provider', 'settled_by__user_profile'
        ).order_by('-settlement_date', '-created_at')
        prov_qs = InsuranceProvider.objects.filter(is_active=True).order_by('name')

        if not is_super and hospital:
            cov_qs = cov_qs.filter(Q(hospital=hospital) | Q(patient__hospital=hospital) | Q(hospital__isnull=True))
            pa_qs = pa_qs.filter(Q(hospital=hospital) | Q(patient__hospital=hospital) | Q(hospital__isnull=True))
            clm_qs = clm_qs.filter(Q(hospital=hospital) | Q(patient__hospital=hospital) | Q(hospital__isnull=True))
            stl_qs = stl_qs.filter(Q(hospital=hospital) | Q(claim__patient__hospital=hospital) | Q(hospital__isnull=True))

        coverages = list(cov_qs[:150])
        pre_auths = list(pa_qs[:150])
        claims = list(clm_qs[:150])
        settlements = list(stl_qs[:150])
        providers = list(prov_qs[:100])

        # Build quick lookup maps by patient_id
        cov_by_pat = {}
        for c in coverages:
            cov_by_pat.setdefault(str(c.patient_id), c)
        pa_by_pat = {}
        for pa in pre_auths:
            pa_by_pat.setdefault(str(pa.patient_id), pa)
        clm_by_pat = {}
        for clm in claims:
            clm_by_pat.setdefault(str(clm.patient_id), clm)

        ipd_insured_admissions = []
        for adm in insured_admissions_raw:
            pid = str(adm.patient_id)
            cov = cov_by_pat.get(pid)
            pa = pa_by_pat.get(pid)
            clm = clm_by_pat.get(pid)
            ipd_insured_admissions.append({
                'admission_id': str(adm.id),
                'admission_number': adm.admission_number,
                'admission_date': timezone.localtime(adm.admission_date).strftime('%Y-%m-%d') if adm.admission_date else '',
                'admission_status': adm.status,
                'patient_id': pid,
                'patient_name': adm.patient.user_profile.full_name if adm.patient.user_profile else 'Patient',
                'patient_mrn': adm.patient.medical_record_number,
                'patient_phone': adm.patient.user_profile.phone_number if adm.patient.user_profile else '',
                'ward_bed': f"{adm.bed.ward.name} / {adm.bed.bed_number}" if adm.bed else 'Pending Bed',
                'doctor_name': f"Dr. {adm.admitting_doctor.user_profile.full_name}" if (adm.admitting_doctor and adm.admitting_doctor.user_profile) else '—',
                'initial_diagnosis': adm.initial_diagnosis,
                'insurance_provider': adm.insurance_provider or (cov.provider.name if (cov and cov.provider) else adm.patient.insurance_provider) or '—',
                'provider_id': str(cov.provider_id) if (cov and cov.provider_id) else '',
                'policy_number': adm.insurance_policy_number or (cov.policy_number if cov else adm.patient.insurance_policy_number) or '—',
                'coverage_id': str(cov.id) if cov else '',
                'policy_verified': bool(cov.is_verified) if cov else False,
                'invoice_id': str(adm.invoice_id) if adm.invoice_id else '',
                'invoice_number': adm.invoice.invoice_number if adm.invoice else '',
                'invoice_total': str(adm.invoice.total_amount) if adm.invoice else '0.00',
                'invoice_balance': str(adm.invoice.balance_amount) if adm.invoice else '0.00',
                'pre_auth_status': pa.status if pa else 'NOT_REQUESTED',
                'pre_auth_approved_amount': str(pa.approved_amount) if pa else '0.00',
                'claim_status': clm.status if clm else 'NOT_FILED',
                'claim_number': clm.claim_number if clm else '',
            })

        # 3. KPIs & Analytics Datasets
        total_claimed = sum((c.claim_amount or Decimal('0.00') for c in claims), Decimal('0.00'))
        total_approved = sum((c.approved_amount or Decimal('0.00') for c in claims), Decimal('0.00'))
        total_settled = sum((c.settled_amount or Decimal('0.00') for c in claims), Decimal('0.00'))
        total_pending_receivable = max(Decimal('0.00'), total_approved - total_settled)

        # Provider-wise breakdown for 2D/3D charts
        prov_chart = {}
        for c in claims:
            pname = c.provider.name if c.provider else 'Other Insurer'
            slot = prov_chart.setdefault(pname, {'provider': pname, 'claimed': Decimal('0.00'), 'approved': Decimal('0.00'), 'settled': Decimal('0.00'), 'count': 0})
            slot['claimed'] += c.claim_amount or Decimal('0.00')
            slot['approved'] += c.approved_amount or Decimal('0.00')
            slot['settled'] += c.settled_amount or Decimal('0.00')
            slot['count'] += 1

        # Claim type distribution
        type_counts = {
            'Cashless': sum(1 for c in claims if c.claim_type == ClaimType.CASHLESS),
            'Reimbursement': sum(1 for c in claims if c.claim_type == ClaimType.REIMBURSEMENT),
            'Corporate': sum(1 for c in claims if c.claim_type == ClaimType.CORPORATE),
        }

        return Response({
            'kpis': {
                'ipd_insured_count': len(ipd_insured_admissions),
                'total_policies': len(coverages),
                'verified_policies': sum(1 for c in coverages if c.is_verified),
                'pending_preauths': sum(1 for p in pre_auths if p.status in (PreAuthStatus.DRAFT, PreAuthStatus.SUBMITTED, PreAuthStatus.UNDER_REVIEW, PreAuthStatus.QUERY_RECEIVED)),
                'approved_preauths': sum(1 for p in pre_auths if p.status in (PreAuthStatus.APPROVED, PreAuthStatus.PARTIALLY_APPROVED)),
                'total_claims': len(claims),
                'total_claimed': str(total_claimed),
                'total_approved': str(total_approved),
                'total_settled': str(total_settled),
                'total_pending_receivable': str(total_pending_receivable),
            },
            'ipd_insured_admissions': ipd_insured_admissions,
            'coverages': PatientInsuranceCoverageSerializer(coverages, many=True).data,
            'providers': InsuranceProviderSerializer(providers, many=True).data,
            'pre_auths': PreAuthorizationRequestSerializer(pre_auths, many=True).data,
            'claims': InsuranceClaimSerializer(claims, many=True).data,
            'settlements': ClaimSettlementSerializer(settlements, many=True).data,
            'analytics': {
                'provider_breakdown': [
                    {
                        'provider': v['provider'],
                        'claimed': float(v['claimed']),
                        'approved': float(v['approved']),
                        'settled': float(v['settled']),
                        'count': v['count'],
                    }
                    for v in sorted(prov_chart.values(), key=lambda x: x['claimed'], reverse=True)[:8]
                ],
                'claim_type_mix': [
                    {'name': k, 'count': v} for k, v in type_counts.items() if v > 0
                ],
                'totals': {
                    'claimed': float(total_claimed),
                    'approved': float(total_approved),
                    'settled': float(total_settled),
                    'pending': float(total_pending_receivable),
                },
            },
        })
