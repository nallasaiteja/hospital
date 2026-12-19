"""
Patient Complaint & Upward Hierarchy Escalation Views.

Hierarchy Routing Rules (strictly hospital-scoped):
- Accused staff member NEVER sees a complaint filed against themselves.
- Clinical staff (Doctor, Nurse, Lab, Radiology, Pharmacy) -> routed to Department Head, Medical Director, Hospital Admin.
- Front Desk / Billing / Staff Behavior / Facility -> routed to Branch Manager, HR Manager, Hospital Admin.
- Mid-level Management (Department Head, Branch Manager, Medical Director, HR Manager) -> routed directly to Hospital Admin (level 2).
- Hospital Admin -> routed directly to Super Admin / Platform Super Admin (level 3).
- Any complaint can be escalated upward (level 1 -> 2 -> 3) by authorized management.
"""

import uuid
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authentication.models import (
    PatientProfile,
    RoleEnum,
    StaffProfile,
    StaffStatus,
    HospitalMembership,
    MembershipStatus,
)
from apps.authentication.permissions import resolve_user_profile
from apps.core.activity_log_service import ActivityLogService
from apps.core.models import (
    ComplaintCategory,
    ComplaintSeverity,
    ComplaintStatus,
    PatientComplaint,
)


MANAGEMENT_ROLES = {
    RoleEnum.DEPARTMENT_HEAD,
    RoleEnum.MEDICAL_DIRECTOR,
    RoleEnum.BRANCH_MANAGER,
    RoleEnum.HR_MANAGER,
    RoleEnum.HOSPITAL_ADMIN,
    RoleEnum.SUPER_ADMIN,
    RoleEnum.PLATFORM_SUPER_ADMIN,
}


def compute_hierarchy_routing(category: str, against_role: str = '', severity: str = 'MEDIUM'):
    """
    Returns (routed_to_roles: list[str], escalation_level: int).
    Always routes strictly ABOVE the accused role.
    """
    role_up = (against_role or '').upper().strip()

    # 1. If complaint is against a Hospital Admin -> escalate to Super Admin (level 3)
    if role_up == RoleEnum.HOSPITAL_ADMIN:
        return [RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN], 3

    # 2. If complaint is against mid-level leadership -> route directly to Hospital Admin (level 2)
    if role_up in {
        RoleEnum.DEPARTMENT_HEAD,
        RoleEnum.MEDICAL_DIRECTOR,
        RoleEnum.BRANCH_MANAGER,
        RoleEnum.HR_MANAGER,
        RoleEnum.FINANCE_MANAGER,
    }:
        roles = [RoleEnum.HOSPITAL_ADMIN]
        if severity == ComplaintSeverity.CRITICAL:
            roles.append(RoleEnum.SUPER_ADMIN)
        return roles, 2

    # 3. Clinical staff or clinical categories -> HOD, Medical Director, Hospital Admin
    if role_up in {RoleEnum.DOCTOR, RoleEnum.NURSE, RoleEnum.LAB_TECHNICIAN, RoleEnum.RADIOLOGY_TECHNICIAN, RoleEnum.PHARMACIST} or category in {
        ComplaintCategory.DOCTOR_CLINICAL,
        ComplaintCategory.NURSING_CARE,
        ComplaintCategory.PHARMACY,
        ComplaintCategory.LAB_DIAGNOSTICS,
    }:
        roles = [RoleEnum.DEPARTMENT_HEAD, RoleEnum.MEDICAL_DIRECTOR, RoleEnum.HOSPITAL_ADMIN]
        if category != ComplaintCategory.DOCTOR_CLINICAL:
            roles.insert(2, RoleEnum.BRANCH_MANAGER)
        if severity == ComplaintSeverity.CRITICAL:
            return roles, 2
        return roles, 1

    # 4. Reception / Billing / Staff Behavior / Facility -> Branch Manager, HR Manager, Hospital Admin
    roles = [RoleEnum.BRANCH_MANAGER, RoleEnum.HR_MANAGER, RoleEnum.HOSPITAL_ADMIN]
    level = 2 if severity == ComplaintSeverity.CRITICAL else 1
    return roles, level


def _resolve_actor_context(request):
    prof = resolve_user_profile(request)
    active_m = getattr(request, 'active_membership', None)
    role_name = (
        active_m.role.name
        if (active_m and active_m.role)
        else (prof.role.name if (prof and prof.role) else None)
    )
    is_super = bool(
        getattr(request.user, 'is_superuser', False)
        or getattr(request, 'is_platform_super_admin', False)
        or role_name in (RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN)
    )
    own_hospital_id = None
    if active_m and active_m.hospital_id:
        own_hospital_id = active_m.hospital_id
    elif prof and hasattr(prof, 'staff_profile') and prof.staff_profile and prof.staff_profile.hospital_id:
        own_hospital_id = prof.staff_profile.hospital_id
    elif prof and hasattr(prof, 'patient_profile') and prof.patient_profile:
        own_hospital_id = prof.patient_profile.hospital_id or getattr(prof.patient_profile.primary_branch, 'hospital_id', None)
    else:
        own_hospital_id = getattr(request, 'active_hospital_id', None)
    return prof, role_name, own_hospital_id, is_super


def _serialize_complaint(c: PatientComplaint, viewer_role: str):
    is_patient_viewer = viewer_role == RoleEnum.PATIENT
    hide_internal = viewer_role in (RoleEnum.PATIENT, RoleEnum.RECEPTIONIST)
    hide_identity = c.is_anonymous and not is_patient_viewer
    pat_name = 'Anonymous Patient' if hide_identity else c.patient.user_profile.full_name
    pat_mrn = 'CONFIDENTIAL' if hide_identity else c.patient.medical_record_number

    return {
        'id': str(c.id),
        'complaint_number': c.complaint_number,
        'hospital_id': str(c.hospital_id),
        'hospital_name': c.hospital.name if c.hospital else '',
        'branch_id': str(c.branch_id) if c.branch_id else None,
        'branch_name': c.branch.name if c.branch else '',
        'department_id': str(c.department_id) if c.department_id else None,
        'department_name': c.department.name if c.department else '',
        'patient_id': str(c.patient_id),
        'patient_name': pat_name,
        'patient_mrn': pat_mrn,
        'is_anonymous': c.is_anonymous,
        'category': c.category,
        'category_display': c.get_category_display(),
        'against_staff_id': str(c.against_staff_id) if c.against_staff_id else None,
        'against_staff_name': (
            c.against_staff.user_profile.full_name
            if c.against_staff
            else (c.against_staff_name or 'General / Unspecified')
        ),
        'against_role': c.against_role or '',
        'subject': c.subject,
        'description': c.description,
        'severity': c.severity,
        'routed_to_roles': c.routed_to_roles or [],
        'escalation_level': c.escalation_level,
        'status': c.status,
        'resolution_notes': c.resolution_notes or '',
        'internal_remarks': '' if hide_internal else (c.internal_remarks or ''),
        'handled_by_name': c.handled_by.full_name if c.handled_by else None,
        'resolved_at': c.resolved_at.isoformat() if c.resolved_at else None,
        'created_at': c.created_at.isoformat() if c.created_at else None,
        'updated_at': c.updated_at.isoformat() if c.updated_at else None,
    }


class ComplaintStaffOptionsView(APIView):
    """
    Returns lightweight list of active staff in the patient's own hospital
    so a patient can pick the staff member when submitting a complaint.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        prof, role_name, own_hospital_id, is_super = _resolve_actor_context(request)
        if not own_hospital_id:
            return Response([], status=status.HTTP_200_OK)

        staff_qs = StaffProfile.objects.select_related(
            'user_profile', 'user_profile__role', 'department', 'branch'
        ).filter(
            hospital_id=own_hospital_id,
            status=StaffStatus.ACTIVE,
            user_profile__is_active=True,
        ).exclude(
            user_profile__role__name__in=[RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN]
        ).order_by('user_profile__first_name')

        results = [
            {
                'id': str(s.id),
                'full_name': s.user_profile.full_name,
                'role': s.user_profile.role.name if s.user_profile.role else '',
                'role_display': s.user_profile.role.display_name if s.user_profile.role else '',
                'designation': s.designation,
                'department_id': str(s.department_id) if s.department_id else None,
                'department_name': s.department.name if s.department else '',
            }
            for s in staff_qs[:200]
        ]
        return Response(results, status=status.HTTP_200_OK)


class PatientComplaintListCreateView(APIView):
    """
    GET:
      - PATIENT: sees ONLY their own submitted complaints.
      - Management (HOD, Medical Director, Branch Manager, HR Manager, Hospital Admin):
        sees ONLY complaints in their OWN hospital routed to their role, EXCLUDING any complaint filed against themselves.
      - SUPER_ADMIN / PLATFORM_SUPER_ADMIN: sees platform-escalated (level >= 3) or all complaints across hospitals.
    POST:
      - PATIENT (or staff filing on behalf of a patient in their hospital): creates a complaint
        and automatically routes it upward in the hospital hierarchy.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        prof, role_name, own_hospital_id, is_super = _resolve_actor_context(request)
        if not prof or not role_name:
            return Response({'error': 'Authenticated profile required.'}, status=status.HTTP_403_FORBIDDEN)

        qs = PatientComplaint.objects.select_related(
            'hospital', 'branch', 'department',
            'patient__user_profile', 'against_staff__user_profile', 'handled_by',
        ).all()

        if role_name == RoleEnum.PATIENT:
            if not hasattr(prof, 'patient_profile'):
                return Response({'summary': {'total': 0, 'open': 0, 'under_review': 0, 'escalated': 0, 'resolved': 0}, 'complaints': []})
            qs = qs.filter(patient=prof.patient_profile)
        elif is_super:
            # Super Admin sees escalated level-3 complaints by default, or all if ?scope=all
            if request.query_params.get('scope') != 'all':
                qs = qs.filter(Q(escalation_level__gte=3) | Q(routed_to_roles__contains=[RoleEnum.SUPER_ADMIN]))
        elif role_name in MANAGEMENT_ROLES:
            if not own_hospital_id:
                return Response({'summary': {'total': 0, 'open': 0, 'under_review': 0, 'escalated': 0, 'resolved': 0}, 'complaints': []})
            # Strict hospital-wise isolation + NEVER show a complaint to the accused person
            qs = qs.filter(hospital_id=own_hospital_id).exclude(against_staff__user_profile=prof)
            # Filter by hierarchy routing unless Hospital Admin (who oversees all hospital complaints)
            if role_name != RoleEnum.HOSPITAL_ADMIN:
                staff_prof = getattr(prof, 'staff_profile', None)
                # Filter complaints routed to this role
                matched_ids = [c.id for c in qs if role_name in (c.routed_to_roles or [])]
                qs = qs.filter(id__in=matched_ids)
                # Department Head sees their own department's complaints (or uncategorized dept)
                if role_name == RoleEnum.DEPARTMENT_HEAD and staff_prof and staff_prof.department_id:
                    qs = qs.filter(Q(department_id=staff_prof.department_id) | Q(department__isnull=True))
        else:
            return Response(
                {'error': 'Only patients and authorized hospital management can view complaints.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        status_filter = request.query_params.get('status')
        if status_filter and status_filter != 'ALL':
            qs = qs.filter(status=status_filter)

        all_items = list(qs[:200])
        summary = {
            'total': len(all_items),
            'open': sum(1 for c in all_items if c.status == ComplaintStatus.OPEN),
            'under_review': sum(1 for c in all_items if c.status == ComplaintStatus.UNDER_REVIEW),
            'escalated': sum(1 for c in all_items if c.status == ComplaintStatus.ESCALATED),
            'resolved': sum(1 for c in all_items if c.status in (ComplaintStatus.RESOLVED, ComplaintStatus.CLOSED)),
        }
        return Response(
            {
                'summary': summary,
                'complaints': [_serialize_complaint(c, role_name) for c in all_items],
            },
            status=status.HTTP_200_OK,
        )

    @transaction.atomic
    def post(self, request):
        prof, role_name, own_hospital_id, is_super = _resolve_actor_context(request)
        if not prof or not role_name:
            return Response({'error': 'Authenticated profile required.'}, status=status.HTTP_403_FORBIDDEN)

        allowed_submitters = MANAGEMENT_ROLES | {RoleEnum.PATIENT, RoleEnum.RECEPTIONIST}
        if role_name not in allowed_submitters:
            return Response(
                {'error': 'Only patients, front-desk receptionists, or hospital management can file a complaint.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        data = request.data
        subject = (data.get('subject') or '').strip()
        description = (data.get('description') or '').strip()
        category = (data.get('category') or ComplaintCategory.OTHER).strip().upper()
        severity = (data.get('severity') or ComplaintSeverity.MEDIUM).strip().upper()
        is_anonymous = bool(data.get('is_anonymous', False))

        if not subject or not description:
            return Response({'error': 'Subject and description are required.'}, status=status.HTTP_400_BAD_REQUEST)
        if category not in ComplaintCategory.values:
            category = ComplaintCategory.OTHER
        if severity not in ComplaintSeverity.values:
            severity = ComplaintSeverity.MEDIUM

        # Resolve Patient
        if role_name == RoleEnum.PATIENT:
            patient = getattr(prof, 'patient_profile', None)
            if not patient:
                return Response({'error': 'Patient profile not initialized.'}, status=status.HTTP_400_BAD_REQUEST)
        else:
            patient_id = data.get('patient_id')
            patient = PatientProfile.objects.select_related('primary_branch', 'hospital').filter(id=patient_id).first()
            if not patient:
                return Response({'error': 'Valid patient_id is required when filing on behalf of a patient.'}, status=status.HTTP_400_BAD_REQUEST)
            if not is_super and own_hospital_id and str(patient.hospital_id) != str(own_hospital_id):
                return Response({'error': 'Cross-tenant violation: patient does not belong to your hospital.'}, status=status.HTTP_403_FORBIDDEN)

        hospital = patient.hospital or (patient.primary_branch.hospital if patient.primary_branch else None)
        branch = patient.primary_branch
        if not hospital:
            return Response({'error': 'Hospital context could not be resolved for this patient.'}, status=status.HTTP_400_BAD_REQUEST)

        # Optional accused staff (must belong to the SAME hospital)
        against_staff = None
        against_role = ''
        department = None
        against_staff_id = data.get('against_staff_id')
        if against_staff_id:
            against_staff = StaffProfile.objects.select_related('user_profile__role', 'department').filter(
                id=against_staff_id, hospital=hospital
            ).first()
            if against_staff:
                against_role = against_staff.user_profile.role.name if against_staff.user_profile.role else ''
                department = against_staff.department

        against_staff_name = (data.get('against_staff_name') or '').strip()
        if against_staff and not against_staff_name:
            against_staff_name = against_staff.user_profile.full_name

        routed_roles, esc_level = compute_hierarchy_routing(category, against_role, severity)
        cmp_number = f"CMP-{timezone.localdate().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

        complaint = PatientComplaint.objects.create(
            complaint_number=cmp_number,
            hospital=hospital,
            branch=branch,
            department=department,
            patient=patient,
            category=category,
            against_staff=against_staff,
            against_staff_name=against_staff_name,
            against_role=against_role,
            subject=subject,
            description=description,
            severity=severity,
            is_anonymous=is_anonymous,
            routed_to_roles=routed_roles,
            escalation_level=esc_level,
            status=ComplaintStatus.ESCALATED if esc_level >= 2 else ComplaintStatus.OPEN,
        )

        ActivityLogService.record(
            action='PATIENT_COMPLAINT_FILED',
            entity_type='PatientComplaint',
            entity_id=str(complaint.id),
            module='SETTINGS_AUDIT',
            request=request,
            user_profile=prof,
            branch=branch,
            new_values={
                'complaint_number': cmp_number,
                'category': category,
                'severity': severity,
                'routed_to_roles': routed_roles,
                'escalation_level': esc_level,
            },
            description=f"Patient complaint {cmp_number} filed and routed to {', '.join(routed_roles)}.",
        )

        return Response(_serialize_complaint(complaint, role_name), status=status.HTTP_201_CREATED)


class PatientComplaintDetailView(APIView):
    """
    PATCH: Management updates complaint status, adds resolution_notes / internal_remarks,
    or escalates the complaint upward to Hospital Admin / Super Admin.
    Strict hospital-wise isolation + accused staff can NEVER modify their own complaint.
    """
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def patch(self, request, pk):
        prof, role_name, own_hospital_id, is_super = _resolve_actor_context(request)
        if not prof or role_name not in MANAGEMENT_ROLES:
            return Response(
                {'error': 'Only authorized hospital management can review or update complaints.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        complaint = PatientComplaint.objects.select_related(
            'hospital', 'branch', 'department', 'patient__user_profile', 'against_staff__user_profile'
        ).filter(id=pk).first()
        if not complaint:
            return Response({'error': 'Complaint not found.'}, status=status.HTTP_404_NOT_FOUND)

        # Strict hospital boundary
        if not is_super and (not own_hospital_id or str(complaint.hospital_id) != str(own_hospital_id)):
            return Response(
                {'error': 'Access Denied (Cross-Tenant Violation): Complaint belongs to another hospital.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Accused staff can NEVER touch a complaint filed against themselves
        if complaint.against_staff and complaint.against_staff.user_profile_id == prof.id:
            return Response(
                {'error': 'Conflict of Interest: You cannot review or modify a complaint filed against yourself.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        data = request.data
        if data.get('escalate'):
            if complaint.escalation_level < 2:
                complaint.escalation_level = 2
                roles = list(complaint.routed_to_roles or [])
                if RoleEnum.HOSPITAL_ADMIN not in roles:
                    roles.append(RoleEnum.HOSPITAL_ADMIN)
                complaint.routed_to_roles = roles
            else:
                complaint.escalation_level = 3
                roles = list(complaint.routed_to_roles or [])
                if RoleEnum.SUPER_ADMIN not in roles:
                    roles.append(RoleEnum.SUPER_ADMIN)
                complaint.routed_to_roles = roles
            complaint.status = ComplaintStatus.ESCALATED

        new_status = data.get('status')
        if new_status and new_status in ComplaintStatus.values:
            complaint.status = new_status
            if new_status in (ComplaintStatus.RESOLVED, ComplaintStatus.CLOSED):
                complaint.resolved_at = timezone.now()

        if 'resolution_notes' in data:
            complaint.resolution_notes = (data.get('resolution_notes') or '').strip()
        if 'internal_remarks' in data:
            complaint.internal_remarks = (data.get('internal_remarks') or '').strip()

        complaint.handled_by = prof
        complaint.save()

        ActivityLogService.record(
            action='PATIENT_COMPLAINT_UPDATED',
            entity_type='PatientComplaint',
            entity_id=str(complaint.id),
            module='SETTINGS_AUDIT',
            request=request,
            user_profile=prof,
            branch=complaint.branch,
            new_values={
                'complaint_number': complaint.complaint_number,
                'status': complaint.status,
                'escalation_level': complaint.escalation_level,
            },
            description=f"Complaint {complaint.complaint_number} updated to {complaint.status} (Level {complaint.escalation_level}).",
        )

        return Response(_serialize_complaint(complaint, role_name), status=status.HTTP_200_OK)
