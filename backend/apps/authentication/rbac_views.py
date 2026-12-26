import uuid
from decimal import Decimal
from django.db import transaction
from django.db.models import Q
from django.utils import timezone
from django.conf import settings
from rest_framework import status, views
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from drf_spectacular.utils import extend_schema

from apps.core.models import Branch, Department
from apps.authentication.models import (
    Role,
    RoleEnum,
    Permission,
    UserProfile,
    HospitalMembership,
    MembershipStatus,
    StaffProfile,
    StaffStatus,
    FinancialApprovalPolicy,
    FinancialApprovalRequest,
    ApprovalRequestStatus,
    FinancialOperationType,
    SecurityAuditEvent,
    SecurityEventType,
)
from apps.authentication.permissions import IsStaffMember, IsSuperAdmin, HasRole
from apps.authentication.rbac_matrix import (
    HR_ASSIGNABLE_ROLES,
    get_default_role_modules,
    get_effective_module_permissions,
)
from apps.core.activity_log_service import ActivityLogService
from apps.authentication.throttling import AuthRateThrottle
from apps.authentication.serializers import (
    RoleSerializer,
    PermissionSerializer,
    UserProfileSerializer,
    StaffProfileSerializer,
    FinancialApprovalPolicySerializer,
    FinancialApprovalRequestSerializer,
    SecurityAuditEventSerializer,
    UserManagementUpdateSerializer,
)


def get_requester_profile(request):
    claims = getattr(request, 'supabase_claims', {})
    sub = claims.get('sub') or request.user.username
    try:
        sub_uuid = uuid.UUID(str(sub))
        profile = UserProfile.objects.select_related('role', 'staff_profile').filter(supabase_user_id=sub_uuid).first()
        if profile:
            return profile
    except (ValueError, TypeError):
        pass
    return UserProfile.objects.select_related('role', 'staff_profile').filter(email=getattr(request.user, 'email', '')).first()


def _resolve_effective_role_and_hospital(request, requester):
    """
    Returns (effective_role_name, own_hospital_id, is_top_level_super).
    For HOSPITAL_ADMIN, own_hospital_id is strictly bound to their own hospital membership/staff profile.
    """
    active_m = getattr(request, 'active_membership', None)
    effective_role = (
        active_m.role.name
        if (active_m and active_m.role)
        else (requester.role.name if (requester and requester.role) else None)
    )
    is_top_level_super = bool(
        request.user.is_superuser
        or getattr(request, 'is_platform_super_admin', False)
        or effective_role in (RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN)
    )
    own_hospital_id = None
    if active_m and active_m.hospital_id:
        own_hospital_id = active_m.hospital_id
    elif requester and hasattr(requester, 'staff_profile') and requester.staff_profile and requester.staff_profile.hospital_id:
        own_hospital_id = requester.staff_profile.hospital_id
    else:
        own_hospital_id = getattr(request, 'active_hospital_id', None)
    return effective_role, own_hospital_id, is_top_level_super


class UserManagementListView(views.APIView):
    """
    User Administration: List, search, and update staff and patient user accounts.
    - SUPER_ADMIN / PLATFORM_SUPER_ADMIN: can monitor all hospitals' employees (with optional ?hospital_id= filter).
    - HOSPITAL_ADMIN: STRICTLY isolated to employees belonging ONLY to their own hospital.
    - HR_MANAGER: scoped to their assigned hospital & branch.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        requester = get_requester_profile(request)
        effective_role, own_hospital_id, is_top_level_super = _resolve_effective_role_and_hospital(request, requester)

        if not is_top_level_super:
            if not requester or effective_role not in [RoleEnum.HOSPITAL_ADMIN, RoleEnum.HR_MANAGER, RoleEnum.AUDITOR]:
                ActivityLogService.record(
                    action='USER_ADMIN_VIEW_DENIED',
                    entity_type='UserProfile',
                    module='USERS_ROLES',
                    request=request,
                    user_profile=requester,
                    status='DENIED',
                    description='Unauthorized attempt to access User & Role Administration.',
                )
                return Response(
                    {'error': 'Unauthorized to view user administration. Only Super Admin, Hospital Admin, HR Manager, and Auditor have access.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        qs = UserProfile.objects.select_related(
            'role', 'staff_profile__branch', 'staff_profile__department', 'patient_profile__primary_branch'
        ).all()

        # STRICT HOSPITAL-WISE VISIBILITY ENFORCEMENT:
        # Hospital Admin / HR / Auditor can NEVER see another hospital's staff or platform super admins.
        if not is_top_level_super:
            if not own_hospital_id:
                return Response([], status=status.HTTP_200_OK)
            qs = qs.filter(
                Q(hospital_memberships__hospital_id=own_hospital_id) |
                Q(staff_profile__hospital_id=own_hospital_id)
            ).exclude(
                role__name__in=[RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN]
            ).distinct()
            effective_scope_hospital_id = own_hospital_id
        else:
            # Super Admin can monitor all hospitals, optionally filtered by ?hospital_id=<uuid>
            hospital_filter = request.query_params.get('hospital_id')
            if hospital_filter and hospital_filter != 'ALL':
                qs = qs.filter(
                    Q(hospital_memberships__hospital_id=hospital_filter) |
                    Q(staff_profile__hospital_id=hospital_filter) |
                    Q(patient_profile__hospital_id=hospital_filter)
                ).distinct()
                effective_scope_hospital_id = hospital_filter
            else:
                effective_scope_hospital_id = None

        # Scope HR Manager to their assigned branch
        if not is_top_level_super and requester and effective_role == RoleEnum.HR_MANAGER:
            hr_staff = getattr(requester, 'staff_profile', None)
            if hr_staff and hr_staff.branch_id:
                qs = qs.filter(Q(staff_profile__branch_id=hr_staff.branch_id) | Q(patient_profile__primary_branch_id=hr_staff.branch_id))

        role = request.query_params.get('role')
        if role and role != 'ALL':
            qs = qs.filter(role__name=role)

        branch_id = request.query_params.get('branch_id')
        if branch_id and branch_id != 'ALL':
            qs = qs.filter(staff_profile__branch_id=branch_id)

        status_param = request.query_params.get('status')
        if status_param == 'ACTIVE':
            qs = qs.filter(is_active=True)
        elif status_param == 'INACTIVE':
            qs = qs.filter(is_active=False)

        search = request.query_params.get('search')
        if search:
            qs = qs.filter(
                Q(first_name__icontains=search) |
                Q(last_name__icontains=search) |
                Q(email__icontains=search) |
                Q(phone_number__icontains=search) |
                Q(staff_profile__employee_id__icontains=search)
            )

        # Prefetch hospital memberships to avoid N+1 and expose per-hospital role/branch
        qs = qs.select_related('staff_profile__hospital', 'patient_profile__hospital').prefetch_related(
            'hospital_memberships__hospital', 'hospital_memberships__role', 'hospital_memberships__branch', 'hospital_memberships__department'
        )

        results = []
        for u in qs[:200]:
            active_m = None
            all_memberships = list(u.hospital_memberships.all())
            if effective_scope_hospital_id:
                active_m = next((m for m in all_memberships if str(m.hospital_id) == str(effective_scope_hospital_id)), None)
            if not active_m and all_memberships:
                active_m = all_memberships[0]
            effective_role_obj = active_m.role if (active_m and active_m.role) else u.role
            hospital_obj = (
                active_m.hospital if active_m
                else (u.staff_profile.hospital if hasattr(u, 'staff_profile') and u.staff_profile else (
                    u.patient_profile.hospital if hasattr(u, 'patient_profile') and u.patient_profile else None
                ))
            )
            custom_mods = None
            if active_m and active_m.custom_allowed_modules is not None:
                custom_mods = active_m.custom_allowed_modules
            elif hasattr(u, 'staff_profile') and u.staff_profile and u.staff_profile.custom_allowed_modules is not None:
                custom_mods = u.staff_profile.custom_allowed_modules
            eff_mods = list(get_effective_module_permissions(effective_role_obj.name, custom_mods).keys())

            item = {
                'id': str(u.id),
                'supabase_user_id': str(u.supabase_user_id),
                'email': u.email,
                'first_name': u.first_name,
                'last_name': u.last_name,
                'full_name': u.full_name,
                'phone_number': u.phone_number,
                'role': effective_role_obj.name,
                'role_name': effective_role_obj.name,
                'role_display': effective_role_obj.display_name,
                'role_display_name': effective_role_obj.display_name,
                'is_active': u.is_active,
                'is_verified': u.is_verified,
                'created_at': u.created_at.isoformat(),
                'hospital_id': str(hospital_obj.id) if hospital_obj else None,
                'hospital_name': hospital_obj.name if hospital_obj else None,
                'hospital_code': hospital_obj.code if hospital_obj else None,
                'hospitals_count': len([m for m in all_memberships if m.membership_status == MembershipStatus.ACTIVE]),
                'allowed_modules': eff_mods,
                'has_custom_modules': custom_mods is not None,
                'default_role_modules': get_default_role_modules(effective_role_obj.name),
                'branch_name': None,
                'department_name': None,
                'designation': None,
            }
            if hasattr(u, 'staff_profile'):
                sp = u.staff_profile
                eff_branch = active_m.branch if (active_m and active_m.branch) else sp.branch
                eff_dept = active_m.department if (active_m and active_m.department) else sp.department
                eff_emp_id = active_m.employee_id if (active_m and active_m.employee_id) else sp.employee_id
                item['branch_id'] = str(eff_branch.id) if eff_branch else None
                item['branch_name'] = eff_branch.name if eff_branch else 'All Branches'
                item['department_id'] = str(eff_dept.id) if eff_dept else None
                item['department_name'] = eff_dept.name if eff_dept else None
                item['designation'] = sp.designation
                item['staff_profile'] = {
                    'employee_id': eff_emp_id,
                    'designation': sp.designation,
                    'specialization': sp.specialization,
                    'hospital_id': str(hospital_obj.id) if hospital_obj else None,
                    'hospital_name': hospital_obj.name if hospital_obj else None,
                    'branch_id': str(eff_branch.id) if eff_branch else None,
                    'branch_name': eff_branch.name if eff_branch else None,
                    'department_id': str(eff_dept.id) if eff_dept else None,
                    'department_name': eff_dept.name if eff_dept else None,
                    'status': sp.status,
                }
            elif hasattr(u, 'patient_profile'):
                pp = u.patient_profile
                item['branch_name'] = pp.primary_branch.name if pp.primary_branch else None
                item['patient_profile'] = {
                    'mrn': pp.medical_record_number,
                    'branch_name': pp.primary_branch.name if pp.primary_branch else None,
                }
            results.append(item)

        return Response(results, status=status.HTTP_200_OK)


class UserManagementDetailView(views.APIView):
    """
    Updates user role, branch, department, and active status with security auditing.
    Prevents self-elevation and prevents deactivating the last Super Administrator.
    """
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def patch(self, request, pk):
        requester = get_requester_profile(request)
        effective_role, own_hospital_id, is_top_level_super = _resolve_effective_role_and_hospital(request, requester)

        if not is_top_level_super:
            if not requester or effective_role not in [RoleEnum.HOSPITAL_ADMIN, RoleEnum.HR_MANAGER]:
                ActivityLogService.record(
                    action='USER_ACCOUNT_MODIFICATION_DENIED',
                    entity_type='UserProfile',
                    entity_id=str(pk),
                    module='USERS_ROLES',
                    request=request,
                    user_profile=requester,
                    status='DENIED',
                    description='Unauthorized attempt to modify user account or role.',
                )
                return Response(
                    {'error': 'Unauthorized to modify user accounts. Only Super Admin, Hospital Admin, and HR Manager can modify staff roles and status.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        target_user = UserProfile.objects.select_related('role', 'staff_profile', 'patient_profile').filter(id=pk).first()
        if not target_user:
            return Response({'error': 'User profile not found.'}, status=status.HTTP_404_NOT_FOUND)

        # Enforce strict cross-tenant isolation: Hospital Admin & HR can ONLY modify users belonging to their OWN hospital
        active_hospital_id = own_hospital_id
        if not is_top_level_super:
            if not own_hospital_id:
                return Response({'error': 'Hospital context required.'}, status=status.HTTP_403_FORBIDDEN)
            belongs_to_hospital = (
                HospitalMembership.objects.filter(user_profile=target_user, hospital_id=own_hospital_id).exists()
                or (hasattr(target_user, 'staff_profile') and target_user.staff_profile and str(target_user.staff_profile.hospital_id) == str(own_hospital_id))
            )
            if not belongs_to_hospital or target_user.role.name in (RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN):
                return Response(
                    {'error': 'Access Denied (Cross-Tenant Violation): You can only manage employees within your own hospital.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        serializer = UserManagementUpdateSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        actor_email = requester.email if requester else 'admin@system.local'

        # Hospital Admin cannot elevate anyone to SUPER_ADMIN or PLATFORM_SUPER_ADMIN
        if not is_top_level_super and 'role_name' in data and data['role_name'] in (RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN):
            return Response(
                {'error': 'Hospital Administrators cannot assign top-level Super Admin roles.'},
                status=status.HTTP_403_FORBIDDEN
            )

        # HR Manager scope & role restrictions
        if not request.user.is_superuser and requester and requester.role.name == RoleEnum.HR_MANAGER:
            if target_user.role.name in [RoleEnum.SUPER_ADMIN, RoleEnum.HOSPITAL_ADMIN, RoleEnum.BRANCH_MANAGER]:
                return Response(
                    {'error': f"HR Managers cannot modify executive or administrative account '{target_user.role.display_name}'."},
                    status=status.HTTP_403_FORBIDDEN
                )
            if 'role_name' in data and data['role_name'] not in HR_ASSIGNABLE_ROLES:
                SecurityAuditEvent.objects.create(
                    event_type=SecurityEventType.UNAUTHORIZED_ACCESS_ATTEMPT,
                    actor_email=actor_email,
                    target_user_id=target_user.supabase_user_id,
                    target_user_email=target_user.email,
                    details={'attempt': f"HR Manager attempted to assign restricted role {data['role_name']}"}
                )
                return Response(
                    {'error': f"HR Managers can only assign approved operational roles and cannot grant '{data['role_name']}'."},
                    status=status.HTTP_403_FORBIDDEN
                )
            hr_staff = getattr(requester, 'staff_profile', None)
            target_staff = getattr(target_user, 'staff_profile', None)
            if hr_staff and hr_staff.branch_id and target_staff and target_staff.branch_id and str(hr_staff.branch_id) != str(target_staff.branch_id):
                return Response(
                    {'error': 'HR Managers can only modify staff accounts within their assigned branch.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        # Rule 1: Prevent deactivating the last Super Admin
        if data.get('is_active') is False and target_user.role.name == RoleEnum.SUPER_ADMIN:
            active_super_admins = UserProfile.objects.filter(role__name=RoleEnum.SUPER_ADMIN, is_active=True).count()
            if active_super_admins <= 1:
                return Response({'error': 'Cannot deactivate the last active Super Administrator.'}, status=status.HTTP_400_BAD_REQUEST)

        # Rule 2: Prevent users from elevating themselves to Super Admin unless already Super Admin
        if 'role_name' in data and data['role_name'] == RoleEnum.SUPER_ADMIN:
            if not request.user.is_superuser and (not requester or requester.role.name != RoleEnum.SUPER_ADMIN):
                SecurityAuditEvent.objects.create(
                    event_type=SecurityEventType.UNAUTHORIZED_ACCESS_ATTEMPT,
                    actor_email=actor_email,
                    target_user_id=target_user.supabase_user_id,
                    target_user_email=target_user.email,
                    details={'attempt': 'Privilege escalation to SUPER_ADMIN denied'}
                )
                return Response({'error': 'Only existing Super Administrators can grant Super Administrator role.'}, status=status.HTTP_403_FORBIDDEN)

        # Update Role
        if 'role_name' in data:
            new_role = Role.objects.filter(name=data['role_name']).first()
            if not new_role:
                return Response({'error': f"Role '{data['role_name']}' does not exist."}, status=status.HTTP_400_BAD_REQUEST)
            old_role_name = target_user.role.name
            target_user.role = new_role
            target_user.save(update_fields=['role'])

            SecurityAuditEvent.objects.create(
                event_type=SecurityEventType.ROLE_REASSIGNED,
                actor_email=actor_email,
                target_user_id=target_user.supabase_user_id,
                target_user_email=target_user.email,
                details={'old_role': old_role_name, 'new_role': new_role.name}
            )

        # Update Active Status
        if 'is_active' in data:
            old_status = target_user.is_active
            target_user.is_active = data['is_active']
            target_user.save(update_fields=['is_active'])

            SecurityAuditEvent.objects.create(
                event_type=SecurityEventType.USER_STATUS_CHANGED,
                actor_email=actor_email,
                target_user_id=target_user.supabase_user_id,
                target_user_email=target_user.email,
                details={'old_status': old_status, 'new_status': data['is_active']}
            )

        # Update basic employee info (first_name, last_name, phone_number)
        updated_user_fields = []
        for field in ('first_name', 'last_name', 'phone_number'):
            if field in data:
                setattr(target_user, field, data[field])
                updated_user_fields.append(field)
        if updated_user_fields:
            target_user.save(update_fields=updated_user_fields)

        # Update Staff Profile attributes (branch, department, designation, staff_status, custom_allowed_modules)
        target_membership = (
            HospitalMembership.objects.filter(user_profile=target_user, hospital_id=active_hospital_id).first()
            if active_hospital_id
            else HospitalMembership.objects.filter(user_profile=target_user).first()
        )
        if 'branch_id' in data and data['branch_id']:
            target_branch = Branch.objects.filter(id=data['branch_id']).first()
            if target_branch and not is_top_level_super and active_hospital_id:
                if str(target_branch.hospital_id) != str(active_hospital_id):
                    return Response(
                        {'error': 'Access Denied (Cross-Tenant Violation): Cannot assign staff to another hospital branch.'},
                        status=status.HTTP_403_FORBIDDEN
                    )
        if 'department_id' in data and data['department_id']:
            target_dept = Department.objects.filter(id=data['department_id']).first()
            if target_dept and not is_top_level_super and active_hospital_id:
                if target_dept.hospital_id and str(target_dept.hospital_id) != str(active_hospital_id):
                    return Response(
                        {'error': 'Access Denied (Cross-Tenant Violation): Cannot assign staff to another hospital department.'},
                        status=status.HTTP_403_FORBIDDEN
                    )

        normalized_allowed_modules = None
        has_allowed_modules_update = 'allowed_modules' in data
        if has_allowed_modules_update:
            raw_mods = data['allowed_modules']
            normalized_allowed_modules = (
                [str(m).upper().strip() for m in raw_mods if str(m).strip()]
                if raw_mods is not None
                else None
            )

        if hasattr(target_user, 'staff_profile'):
            sp = target_user.staff_profile
            updated_sp_fields = []
            if 'branch_id' in data:
                branch = Branch.objects.filter(id=data['branch_id']).first()
                if branch and (is_top_level_super or not active_hospital_id or str(sp.hospital_id) == str(active_hospital_id)):
                    sp.branch = branch
                    updated_sp_fields.append('branch')
            if 'department_id' in data:
                dept = Department.objects.filter(id=data['department_id']).first() if data['department_id'] else None
                if is_top_level_super or not active_hospital_id or str(sp.hospital_id) == str(active_hospital_id):
                    sp.department = dept
                    updated_sp_fields.append('department')
            if 'designation' in data:
                sp.designation = data['designation']
                updated_sp_fields.append('designation')
            if 'staff_status' in data:
                sp.status = data['staff_status']
                updated_sp_fields.append('status')
                # Keep user_profile.is_active synced when suspending/resigning/reactivating
                if data['staff_status'] in (StaffStatus.SUSPENDED, StaffStatus.RESIGNED) and 'is_active' not in data:
                    target_user.is_active = False
                    target_user.save(update_fields=['is_active'])
                elif data['staff_status'] == StaffStatus.ACTIVE and 'is_active' not in data:
                    target_user.is_active = True
                    target_user.save(update_fields=['is_active'])
            elif 'is_active' in data:
                sp.status = StaffStatus.ACTIVE if data['is_active'] else StaffStatus.SUSPENDED
                updated_sp_fields.append('status')
            if has_allowed_modules_update:
                sp.custom_allowed_modules = normalized_allowed_modules
                updated_sp_fields.append('custom_allowed_modules')

            if updated_sp_fields:
                sp.save(update_fields=updated_sp_fields)

        if target_membership:
            updated_m_fields = []
            if 'role_name' in data:
                target_membership.role = target_user.role
                updated_m_fields.append('role')
            if 'branch_id' in data:
                branch = Branch.objects.filter(id=data['branch_id']).first()
                if branch:
                    target_membership.branch = branch
                    updated_m_fields.append('branch')
            if 'department_id' in data:
                target_membership.department = Department.objects.filter(id=data['department_id']).first() if data['department_id'] else None
                updated_m_fields.append('department')
            if 'staff_status' in data:
                target_membership.membership_status = (
                    MembershipStatus.ACTIVE if data['staff_status'] == StaffStatus.ACTIVE else MembershipStatus.SUSPENDED
                )
                updated_m_fields.append('membership_status')
            elif 'is_active' in data:
                target_membership.membership_status = MembershipStatus.ACTIVE if data['is_active'] else MembershipStatus.SUSPENDED
                updated_m_fields.append('membership_status')
            if has_allowed_modules_update:
                target_membership.custom_allowed_modules = normalized_allowed_modules
                updated_m_fields.append('custom_allowed_modules')
            if updated_m_fields:
                target_membership.save(update_fields=updated_m_fields)

        ActivityLogService.record(
            action='USER_ACCOUNT_UPDATED',
            entity_type='UserProfile',
            entity_id=str(target_user.id),
            module='USERS_ROLES',
            request=request,
            user_profile=requester,
            new_values={
                'target_email': target_user.email,
                'role': target_user.role.name,
                'is_active': target_user.is_active,
                'updated_fields': list(data.keys()),
            },
            description=f"Updated user account {target_user.email} (Role: {target_user.role.display_name}).",
        )

        return Response({'message': f'User {target_user.email} updated successfully.'}, status=status.HTTP_200_OK)


class StaffPasswordResetView(views.APIView):
    """
    Allows Hospital Admin (strictly for their own hospital's employees) or Super Admin
    to reset an employee's password directly in Supabase Auth and Django User.
    """
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, pk):
        requester = get_requester_profile(request)
        effective_role, own_hospital_id, is_top_level_super = _resolve_effective_role_and_hospital(request, requester)

        if not is_top_level_super and effective_role != RoleEnum.HOSPITAL_ADMIN:
            return Response(
                {'error': 'Only Super Admin or Hospital Admin can reset employee passwords.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        target_user = UserProfile.objects.select_related('role', 'staff_profile').filter(id=pk).first()
        if not target_user:
            return Response({'error': 'Employee account not found.'}, status=status.HTTP_404_NOT_FOUND)

        # Strict hospital-wise isolation
        if not is_top_level_super:
            belongs_to_hospital = (
                own_hospital_id
                and (
                    HospitalMembership.objects.filter(user_profile=target_user, hospital_id=own_hospital_id).exists()
                    or (hasattr(target_user, 'staff_profile') and target_user.staff_profile and str(target_user.staff_profile.hospital_id) == str(own_hospital_id))
                )
            )
            if not belongs_to_hospital or target_user.role.name in (RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN):
                return Response(
                    {'error': 'Access Denied (Cross-Tenant Violation): You can only reset passwords for employees of your own hospital.'},
                    status=status.HTTP_403_FORBIDDEN,
                )

        from django.contrib.auth import get_user_model
        from apps.authentication.supabase_admin import (
            generate_secure_password,
            reset_supabase_user_password,
        )

        new_password = (request.data.get('new_password') or '').strip() or generate_secure_password('Merugu')
        if len(new_password) < 8:
            return Response({'error': 'Password must be at least 8 characters long.'}, status=status.HTTP_400_BAD_REQUEST)

        supabase_synced = reset_supabase_user_password(
            target_user.supabase_user_id,
            new_password,
            email=target_user.email,
        )

        DjangoUser = get_user_model()
        dj_user = DjangoUser.objects.filter(username=str(target_user.supabase_user_id)).first() or DjangoUser.objects.filter(email__iexact=target_user.email).first()
        if dj_user:
            dj_user.set_password(new_password)
            dj_user.save()

        SecurityAuditEvent.objects.create(
            event_type=SecurityEventType.PASSWORD_RESET_REQUESTED,
            actor_email=requester.email if requester else 'admin@system.local',
            target_user_id=target_user.supabase_user_id,
            target_user_email=target_user.email,
            details={'reset_by_role': effective_role, 'supabase_synced': supabase_synced},
        )

        return Response(
            {
                'status': 'password_reset',
                'email': target_user.email,
                'full_name': target_user.full_name,
                'new_password': new_password,
                'supabase_synced': supabase_synced,
            },
            status=status.HTTP_200_OK,
        )


class PermissionsListView(views.APIView):
    """
    Returns all 192 system granular permission tokens grouped by module and action.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        perms = Permission.objects.all().order_by('module', 'code')
        serializer = PermissionSerializer(perms, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class RolePermissionsDetailView(views.APIView):
    """
    Manage granular permissions assigned to a specific role.
    Supports role lookup by UUID or role name string (e.g. 'DOCTOR').
    """
    permission_classes = [IsAuthenticated]

    def _get_role(self, pk):
        import uuid
        try:
            val_uuid = uuid.UUID(str(pk))
            role = Role.objects.filter(id=val_uuid).prefetch_related('permissions').first()
            if role:
                return role
        except (ValueError, AttributeError):
            pass
        return Role.objects.filter(name__iexact=str(pk)).prefetch_related('permissions').first()

    def get(self, request, pk):
        role = self._get_role(pk)
        if not role:
            return Response({'error': 'Role not found.'}, status=status.HTTP_404_NOT_FOUND)
        codes = [p.code for p in role.permissions.all()]
        return Response({
            'role_id': str(role.id),
            'role_name': role.name,
            'display_name': role.display_name,
            'permissions': codes,
            'permission_codes': codes,
            'permissions_count': len(codes),
        }, status=status.HTTP_200_OK)

    @transaction.atomic
    def post(self, request, pk):
        return self._save_permissions(request, pk)

    @transaction.atomic
    def put(self, request, pk):
        return self._save_permissions(request, pk)

    def _save_permissions(self, request, pk):
        requester = get_requester_profile(request)
        if not request.user.is_superuser:
            if not requester or requester.role.name != RoleEnum.SUPER_ADMIN:
                ActivityLogService.record(
                    action='ROLE_PERMISSION_UPDATE_DENIED',
                    entity_type='Role',
                    entity_id=str(pk),
                    module='USERS_ROLES',
                    request=request,
                    user_profile=requester,
                    status='DENIED',
                    description='Unauthorized attempt to modify system role permissions. Only Super Admin is authorized.',
                )
                return Response({'error': 'Unauthorized to modify role permissions. Super Administrator privileges required.'}, status=status.HTTP_403_FORBIDDEN)

        role = self._get_role(pk)
        if not role:
            return Response({'error': 'Role not found.'}, status=status.HTTP_404_NOT_FOUND)

        permission_codes = request.data.get('permissions') or request.data.get('permission_codes') or []
        valid_perms = Permission.objects.filter(code__in=permission_codes)
        role.permissions.set(valid_perms)

        actor_email = requester.email if requester else 'admin@system.local'
        SecurityAuditEvent.objects.create(
            event_type=SecurityEventType.PERMISSIONS_UPDATED,
            actor_email=actor_email,
            details={'role': role.name, 'assigned_permissions_count': valid_perms.count()}
        )

        codes = [p.code for p in role.permissions.all()]
        return Response({
            'message': f"Updated permissions for role '{role.display_name}'.",
            'permissions_count': valid_perms.count(),
            'permission_codes': codes,
            'permissions': codes,
        }, status=status.HTTP_200_OK)


class FinancialApprovalPolicyView(views.APIView):
    """
    Configurable Financial Approval Limits: List and configure monetary thresholds per operation.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        policies = FinancialApprovalPolicy.objects.select_related('approver_role', 'branch').all()
        serializer = FinancialApprovalPolicySerializer(policies, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @transaction.atomic
    def post(self, request):
        requester = get_requester_profile(request)
        if not request.user.is_superuser:
            if not requester or requester.role.name not in [RoleEnum.SUPER_ADMIN, RoleEnum.FINANCE_MANAGER]:
                return Response({'error': 'Unauthorized to configure financial approval policies. Super Admin or Finance Manager required.'}, status=status.HTTP_403_FORBIDDEN)

        data = request.data
        approver_role = Role.objects.filter(id=data.get('approver_role')).first() or Role.objects.filter(name=data.get('approver_role_name')).first()
        if not approver_role:
            return Response({'error': 'Valid approver role required.'}, status=status.HTTP_400_BAD_REQUEST)

        policy = FinancialApprovalPolicy.objects.create(
            operation_type=data.get('operation_type'),
            min_amount=Decimal(str(data.get('min_amount', '0.00'))),
            max_amount=Decimal(str(data['max_amount'])) if data.get('max_amount') else None,
            approver_role=approver_role,
            requires_separation_of_duties=data.get('requires_separation_of_duties', True),
            description=data.get('description', '')
        )
        return Response(FinancialApprovalPolicySerializer(policy).data, status=status.HTTP_201_CREATED)


class FinancialApprovalRequestView(views.APIView):
    """
    List and submit financial approval requests.
    Enforces separation of duties and financial approval limits.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        qs = FinancialApprovalRequest.objects.select_related(
            'requested_by__user_profile__role',
            'reviewed_by__user_profile',
            'branch'
        ).all()

        status_param = request.query_params.get('status')
        if status_param and status_param != 'ALL':
            qs = qs.filter(status=status_param)

        op_type = request.query_params.get('operation_type')
        if op_type:
            qs = qs.filter(operation_type=op_type)

        serializer = FinancialApprovalRequestSerializer(qs[:50], many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

    @transaction.atomic
    def post(self, request):
        requester = get_requester_profile(request)
        staff = getattr(requester, 'staff_profile', None)
        if not staff:
            return Response({'error': 'Only active staff can initiate financial approval requests.'}, status=status.HTTP_403_FORBIDDEN)

        data = request.data
        req_number = f"FAR-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

        req_obj = FinancialApprovalRequest.objects.create(
            request_number=req_number,
            operation_type=data.get('operation_type'),
            entity_type=data.get('entity_type', 'Invoice'),
            entity_id=uuid.UUID(data.get('entity_id', str(uuid.uuid4()))),
            amount=Decimal(str(data.get('amount', '0.00'))),
            reason=data.get('reason', 'Transaction exceeds standard authorization threshold'),
            requested_by=staff,
            branch=staff.branch,
            requires_separation_of_duties=data.get('requires_separation_of_duties', True),
            status=ApprovalRequestStatus.PENDING,
        )
        return Response(FinancialApprovalRequestSerializer(req_obj).data, status=status.HTTP_201_CREATED)


class FinancialApprovalActionView(views.APIView):
    """
    Decision action: APPROVE or REJECT a financial request.
    STRICT ENFORCEMENT:
    1. Separation of duties: Creator CANNOT approve their own transaction.
    2. Role check: Reviewer must have designated approval authority.
    """
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, pk):
        requester = get_requester_profile(request)
        reviewer_staff = getattr(requester, 'staff_profile', None)

        approval_req = FinancialApprovalRequest.objects.select_related('requested_by__user_profile').filter(id=pk).first()
        if not approval_req:
            return Response({'error': 'Financial approval request not found.'}, status=status.HTTP_404_NOT_FOUND)

        if approval_req.status != ApprovalRequestStatus.PENDING:
            return Response({'error': f'Request is already {approval_req.status}.'}, status=status.HTTP_400_BAD_REQUEST)

        action = request.data.get('action')
        comments = request.data.get('comments', '')

        # SEPARATION OF DUTIES CHECK
        if approval_req.requires_separation_of_duties:
            if reviewer_staff and approval_req.requested_by_id == reviewer_staff.id:
                SecurityAuditEvent.objects.create(
                    event_type=SecurityEventType.UNAUTHORIZED_ACCESS_ATTEMPT,
                    actor_email=requester.email if requester else 'unknown',
                    details={
                        'violation': 'Prohibited self-approval of financial transaction',
                        'request_number': approval_req.request_number,
                        'amount': str(approval_req.amount)
                    }
                )
                return Response({
                    'error': 'Separation of duties violation: Transaction creators are strictly prohibited from approving their own financial requests.'
                }, status=status.HTTP_403_FORBIDDEN)

        # ROLE PERMISSION CHECK: Branch Manager and Hospital Admin have read-only monitoring access
        allowed_roles = [RoleEnum.SUPER_ADMIN, RoleEnum.FINANCE_MANAGER, RoleEnum.ACCOUNTANT, RoleEnum.INVESTMENT_MANAGER, RoleEnum.PROCUREMENT_OFFICER]
        if not request.user.is_superuser and (not requester or requester.role.name not in allowed_roles):
            ActivityLogService.record(
                action='FINANCIAL_APPROVAL_DENIED',
                entity_type='FinancialApprovalRequest',
                entity_id=str(approval_req.id),
                module='TRANSACTIONS',
                request=request,
                user_profile=requester,
                status='DENIED',
                description=f"Unauthorized attempt to approve/reject financial request {approval_req.request_number}.",
            )
            return Response({'error': 'You do not possess the financial approval authority for this transaction.'}, status=status.HTTP_403_FORBIDDEN)

        actor_email = requester.email if requester else 'admin@system.local'

        if action == 'APPROVE':
            approval_req.status = ApprovalRequestStatus.APPROVED
            approval_req.reviewed_by = reviewer_staff
            approval_req.reviewed_at = timezone.now()
            approval_req.review_comments = comments
            approval_req.save()

            SecurityAuditEvent.objects.create(
                event_type=SecurityEventType.FINANCIAL_APPROVED,
                actor_email=actor_email,
                details={
                    'request_number': approval_req.request_number,
                    'amount': str(approval_req.amount),
                    'operation_type': approval_req.operation_type,
                    'comments': comments,
                }
            )
            return Response({'message': f'Financial request {approval_req.request_number} APPROVED successfully.'}, status=status.HTTP_200_OK)

        elif action == 'REJECT':
            approval_req.status = ApprovalRequestStatus.REJECTED
            approval_req.reviewed_by = reviewer_staff
            approval_req.reviewed_at = timezone.now()
            approval_req.review_comments = comments
            approval_req.save()

            SecurityAuditEvent.objects.create(
                event_type=SecurityEventType.FINANCIAL_REJECTED,
                actor_email=actor_email,
                details={
                    'request_number': approval_req.request_number,
                    'amount': str(approval_req.amount),
                    'operation_type': approval_req.operation_type,
                    'rejection_reason': comments,
                }
            )
            return Response({'message': f'Financial request {approval_req.request_number} REJECTED.'}, status=status.HTTP_200_OK)

        return Response({'error': "Invalid action. Use 'APPROVE' or 'REJECT'."}, status=status.HTTP_400_BAD_REQUEST)


class SecurityAuditEventsView(views.APIView):
    """
    Read-only endpoint for security, access control, and compliance auditing.
    Auditors and Administrators can inspect immutable event logs.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        requester = get_requester_profile(request)
        effective_role, own_hospital_id, is_top_level_super = _resolve_effective_role_and_hospital(request, requester)
        if not is_top_level_super:
            if not requester or effective_role not in [RoleEnum.HOSPITAL_ADMIN, RoleEnum.AUDITOR]:
                return Response({'error': 'Auditor or Administrator privileges required to inspect security logs.'}, status=status.HTTP_403_FORBIDDEN)

        qs = SecurityAuditEvent.objects.all()
        # Strict hospital-wise isolation: Hospital Admin / Auditor ONLY see events for their own hospital's users
        if not is_top_level_super:
            if not own_hospital_id:
                return Response([], status=status.HTTP_200_OK)
            hospital_emails = list(
                UserProfile.objects.filter(
                    Q(hospital_memberships__hospital_id=own_hospital_id) |
                    Q(staff_profile__hospital_id=own_hospital_id)
                ).values_list('email', flat=True).distinct()
            )
            qs = qs.filter(Q(actor_email__in=hospital_emails) | Q(target_user_email__in=hospital_emails))

        event_type = request.query_params.get('event_type')
        if event_type:
            qs = qs.filter(event_type=event_type)

        search = request.query_params.get('search')
        if search:
            qs = qs.filter(Q(actor_email__icontains=search) | Q(target_user_email__icontains=search))

        serializer = SecurityAuditEventSerializer(qs[:100], many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class PasswordRecoveryView(views.APIView):
    """
    Password recovery initiation. Coordinates with Supabase Auth password reset.
    Logs security audit event for tracking. Rate limited to 10 requests / minute.
    """
    permission_classes = [AllowAny]
    throttle_classes = [AuthRateThrottle]

    def post(self, request):
        email = request.data.get('email', '').strip().lower()
        if not email:
            return Response({'error': 'Email address is required.'}, status=status.HTTP_400_BAD_REQUEST)

        user_exists = UserProfile.objects.filter(email=email).exists()

        SecurityAuditEvent.objects.create(
            event_type=SecurityEventType.PASSWORD_RESET_REQUESTED,
            actor_email=email,
            details={'user_exists': user_exists, 'ip': request.META.get('REMOTE_ADDR', '')}
        )

        return Response({
            'message': 'If an account exists with this email address, password recovery instructions have been dispatched.'
        }, status=status.HTTP_200_OK)


class MFAStatusView(views.APIView):
    """
    Multi-Factor Authentication status inquiry and verification check.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        claims = getattr(request, 'supabase_claims', {})
        amr = claims.get('amr', [])
        is_mfa_enabled = any(factor.get('method') in ['totp', 'mfa'] for factor in amr) if isinstance(amr, list) else False
        requester = get_requester_profile(request)
        role_name = requester.role.name if requester and requester.role else 'STAFF'

        return Response({
            'user': request.user.email,
            'email': request.user.email,
            'role': role_name,
            'is_mfa_enabled': is_mfa_enabled,
            'mfa_enforced': is_mfa_enabled,
            'supported_methods': ['TOTP (Authenticator App)', 'SMS / Email OTP'],
            'status': 'ACTIVE' if is_mfa_enabled else 'OPTIONAL',
        }, status=status.HTTP_200_OK)
