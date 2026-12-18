import uuid
import datetime
import logging
from django.db import transaction
from django.db.models import Q
from django.conf import settings
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated, AllowAny
from drf_spectacular.utils import extend_schema, OpenApiResponse

logger = logging.getLogger(__name__)

from apps.core.models import Branch, Department, AuditLog
from apps.authentication.models import (
    Role,
    RoleEnum,
    UserProfile,
    HospitalMembership,
    MembershipStatus,
    StaffProfile,
    PatientProfile,
    StaffStatus,
)
from apps.core.tenant_queryset import validate_branch_belongs_to_tenant
from apps.authentication.permissions import IsStaffMember, IsSuperAdmin, HasRole, resolve_user_profile
from apps.authentication.rbac_matrix import (
    ROLE_MODULE_ACTIONS,
    STRICT_READ_ONLY_ROLES,
    HR_ASSIGNABLE_ROLES,
    get_role_data_scope,
    get_default_role_modules,
    get_effective_module_permissions,
)
from apps.core.activity_log_service import ActivityLogService
from apps.authentication.serializers import (
    UserProfileSerializer,
    StaffProfileSerializer,
    PatientProfileSerializer,
    PatientProfileInitSerializer,
    StaffProvisioningSerializer,
    RoleSerializer,
)


class CurrentUserView(APIView):
    """
    Returns the authenticated user's profile, role, assigned permissions,
    and attached staff or patient profile.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Get Current User Profile & Permissions",
        responses={200: OpenApiResponse(description="User session details")},
    )
    def get(self, request):
        claims = getattr(request, 'supabase_claims', {})
        sub = claims.get('sub') or request.user.username

        try:
            user_profile = UserProfile.objects.select_related(
                'role'
            ).prefetch_related('role__permissions').get(supabase_user_id=sub)
        except UserProfile.DoesNotExist:
            return Response({
                'is_initialized': False,
                'email': request.user.email or claims.get('email', ''),
                'supabase_user_id': sub,
                'claims': claims,
                'message': 'Profile has not been initialized in HMS. Complete profile initialization.',
            }, status=status.HTTP_200_OK)

        from apps.core.tenant_middleware import (
            get_user_active_memberships,
            resolve_active_tenant_for_request,
        )

        # Resolve active tenant & membership cleanly (do not raise on suspended so UI can show status)
        try:
            active_hospital = resolve_active_tenant_for_request(request, require_active_hospital=False)
        except Exception:
            active_hospital = None

        memberships = get_user_active_memberships(user_profile)
        active_membership = getattr(request, 'active_membership', None)

        # Effective role comes from the active hospital membership when present
        effective_role_obj = active_membership.role if (active_membership and active_membership.role) else user_profile.role
        role_name = effective_role_obj.name if effective_role_obj else user_profile.role.name

        memberships_payload = []
        for m in memberships:
            plan = getattr(m.hospital, 'subscription_plan', None)
            memberships_payload.append({
                'id': str(m.id),
                'hospital_id': str(m.hospital_id),
                'hospital_name': m.hospital.name,
                'hospital_code': m.hospital.code,
                'hospital_status': m.hospital.status,
                'hospital_logo': m.hospital.logo_url,
                'role': m.role.name,
                'role_display': m.role.display_name,
                'branch_id': str(m.branch_id) if m.branch_id else None,
                'branch_name': m.branch.name if m.branch else None,
                'department_id': str(m.department_id) if m.department_id else None,
                'department_name': m.department.name if m.department else None,
                'employee_id': m.employee_id,
                'membership_status': m.membership_status,
                'is_primary': m.is_primary,
                'plan_code': plan.code if plan else None,
                'enabled_modules': plan.enabled_modules if plan else ['*'],
            })

        requested_hospital_header = request.headers.get('X-Hospital-ID') or request.META.get('HTTP_X_HOSPITAL_ID')
        requires_hospital_selection = (
            role_name != RoleEnum.PLATFORM_SUPER_ADMIN
            and len(memberships_payload) > 1
            and not requested_hospital_header
        )

        # Effective per-employee module permissions (custom overrides if assigned, else role default)
        custom_modules = None
        if active_membership and active_membership.custom_allowed_modules is not None:
            custom_modules = active_membership.custom_allowed_modules
        elif hasattr(user_profile, 'staff_profile') and user_profile.staff_profile.custom_allowed_modules is not None:
            custom_modules = user_profile.staff_profile.custom_allowed_modules

        effective_module_perms = get_effective_module_permissions(role_name, custom_modules)

        data = {
            'is_initialized': True,
            'user': UserProfileSerializer(user_profile).data,
            'role': role_name,
            'is_platform_super_admin': role_name == RoleEnum.PLATFORM_SUPER_ADMIN,
            'permissions': [p.code for p in effective_role_obj.permissions.all()] if effective_role_obj else [],
            'module_permissions': effective_module_perms,
            'allowed_modules': list(effective_module_perms.keys()),
            'has_custom_modules': custom_modules is not None,
            'default_role_modules': get_default_role_modules(role_name),
            'data_scope': get_role_data_scope(role_name),
            'is_read_only': role_name in STRICT_READ_ONLY_ROLES,
            'memberships': memberships_payload,
            'requires_hospital_selection': requires_hospital_selection,
            'active_hospital': (
                {
                    'id': str(active_hospital.id),
                    'name': active_hospital.name,
                    'code': active_hospital.code,
                    'status': active_hospital.status,
                    'hospital_type': active_hospital.hospital_type,
                    'logo_url': active_hospital.logo_url,
                    'currency': active_hospital.currency,
                    'timezone': active_hospital.timezone,
                    'onboarding_completed': active_hospital.onboarding_completed,
                }
                if active_hospital else None
            ),
            'active_membership_id': str(active_membership.id) if active_membership else None,
            'claims': claims,
        }

        # Attach Staff or Patient profile if available
        if hasattr(user_profile, 'staff_profile'):
            staff_data = StaffProfileSerializer(user_profile.staff_profile).data
            if active_membership and active_membership.branch_id:
                staff_data['branch'] = str(active_membership.branch_id)
                staff_data['branch_id'] = str(active_membership.branch_id)
                staff_data['branch_name'] = active_membership.branch.name
            if active_membership and active_membership.hospital_id:
                staff_data['hospital'] = str(active_membership.hospital_id)
            data['staff_profile'] = staff_data
        elif hasattr(user_profile, 'patient_profile'):
            data['patient_profile'] = PatientProfileSerializer(user_profile.patient_profile).data

        return Response(data, status=status.HTTP_200_OK)

    def patch(self, request):
        user_profile = resolve_user_profile(request)
        if not user_profile:
            return Response({'error': 'UserProfile not found for current session.'}, status=status.HTTP_404_NOT_FOUND)

        if hasattr(user_profile, 'staff_profile') and 'is_on_duty' in request.data:
            staff = user_profile.staff_profile
            staff.is_on_duty = bool(request.data['is_on_duty'])
            staff.save(update_fields=['is_on_duty', 'updated_at'])

        return self.get(request)


class SwitchHospitalView(APIView):
    """
    Validates that the authenticated user holds an ACTIVE membership in the target hospital
    and returns the updated tenant session context (role, permissions, branch, hospital).
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        from apps.authentication.models import HospitalMembership, MembershipStatus, SecurityAuditEvent, SecurityEventType
        from apps.core.models import HospitalStatus

        hospital_id = request.data.get('hospital_id')
        if not hospital_id:
            return Response({'error': 'hospital_id is required.'}, status=status.HTTP_400_BAD_REQUEST)

        user_profile = resolve_user_profile(request)
        if not user_profile:
            return Response({'error': 'User profile not found.'}, status=status.HTTP_404_NOT_FOUND)

        membership = (
            HospitalMembership.objects.select_related('hospital', 'role', 'branch', 'department')
            .prefetch_related('role__permissions')
            .filter(
                user_profile=user_profile,
                hospital_id=hospital_id,
                membership_status=MembershipStatus.ACTIVE,
            )
            .first()
        )
        if not membership:
            SecurityAuditEvent.objects.create(
                event_type=SecurityEventType.UNAUTHORIZED_ACCESS_ATTEMPT,
                actor_email=user_profile.email,
                actor_user_id=user_profile.supabase_user_id,
                ip_address=request.META.get('REMOTE_ADDR', '')[:50],
                details={'action': 'switch_hospital', 'attempted_hospital_id': str(hospital_id)},
            )
            return Response(
                {'error': 'Access Denied: You do not have an active membership in this hospital.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        if membership.hospital.status in (HospitalStatus.SUSPENDED, HospitalStatus.INACTIVE) or not membership.hospital.is_active:
            return Response(
                {'error': f"Hospital '{membership.hospital.name}' is currently {membership.hospital.status.lower()}."},
                status=status.HTTP_403_FORBIDDEN,
            )

        role_name = membership.role.name
        return Response({
            'status': 'switched',
            'active_hospital': {
                'id': str(membership.hospital_id),
                'name': membership.hospital.name,
                'code': membership.hospital.code,
                'status': membership.hospital.status,
                'currency': membership.hospital.currency,
                'timezone': membership.hospital.timezone,
            },
            'active_membership_id': str(membership.id),
            'role': role_name,
            'role_display': membership.role.display_name,
            'branch_id': str(membership.branch_id) if membership.branch_id else None,
            'branch_name': membership.branch.name if membership.branch else None,
            'permissions': [p.code for p in membership.role.permissions.all()],
            'module_permissions': ROLE_MODULE_ACTIONS.get(role_name, {}),
            'data_scope': get_role_data_scope(role_name),
            'is_read_only': role_name in STRICT_READ_ONLY_ROLES,
        }, status=status.HTTP_200_OK)


class PatientProfileInitView(APIView):
    """
    Initializes a patient profile for an authenticated Supabase user.
    Strictly forces role to PATIENT server-side, preventing privilege escalation.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Initialize Patient Profile",
        request=PatientProfileInitSerializer,
        responses={201: PatientProfileSerializer},
    )
    @transaction.atomic
    def post(self, request):
        serializer = PatientProfileInitSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        validated_data = serializer.validated_data

        claims = getattr(request, 'supabase_claims', {})
        supabase_uid = claims.get('sub') or request.user.username
        email = request.user.email or claims.get('email', f"patient_{uuid.uuid4().hex[:6]}@example.com")

        # Resolve PATIENT role
        patient_role, _ = Role.objects.get_or_create(
            name=RoleEnum.PATIENT,
            defaults={'display_name': 'Patient', 'description': 'Patient self-service portal'}
        )

        # Resolve primary branch
        branch_id = validated_data.get('primary_branch_id')
        if branch_id:
            try:
                branch = Branch.objects.get(id=branch_id, is_active=True)
            except Branch.DoesNotExist:
                return Response(
                    {'primary_branch_id': ['Branch not found or inactive.']},
                    status=status.HTTP_400_BAD_REQUEST
                )
        else:
            branch = Branch.objects.filter(is_main_branch=True, is_active=True).first()
            if not branch:
                branch = Branch.objects.filter(is_active=True).first()

        if not branch:
            return Response(
                {'error': 'No active hospital branch available for registration.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Extract user profile attributes
        first_name = validated_data.get('first_name') or claims.get('user_metadata', {}).get('first_name', '')
        last_name = validated_data.get('last_name') or claims.get('user_metadata', {}).get('last_name', '')
        phone_number = validated_data.get('phone_number') or claims.get('user_metadata', {}).get('phone_number', '')

        user_profile, created = UserProfile.objects.update_or_create(
            supabase_user_id=supabase_uid,
            defaults={
                'email': email,
                'first_name': first_name or 'Patient',
                'last_name': last_name or '',
                'phone_number': phone_number,
                'role': patient_role,
                'is_verified': True,
                'is_active': True,
            }
        )

        # Generate unique MRN if patient profile does not exist
        if not hasattr(user_profile, 'patient_profile'):
            year = datetime.date.today().year
            count = PatientProfile.objects.count() + 1
            mrn = f"MRN-{year}-{count:05d}"
            while PatientProfile.objects.filter(medical_record_number=mrn).exists():
                count += 1
                mrn = f"MRN-{year}-{count:05d}"

            patient_profile = PatientProfile.objects.create(
                user_profile=user_profile,
                primary_branch=branch,
                medical_record_number=mrn,
                date_of_birth=validated_data.get('date_of_birth'),
                gender=validated_data.get('gender'),
                blood_group=validated_data.get('blood_group', ''),
                emergency_contact_name=validated_data.get('emergency_contact_name', ''),
                emergency_contact_phone=validated_data.get('emergency_contact_phone', ''),
                emergency_contact_relation=validated_data.get('emergency_contact_relation', ''),
                allergies=validated_data.get('allergies', []),
                chronic_conditions=validated_data.get('chronic_conditions', []),
                insurance_provider=validated_data.get('insurance_provider', ''),
                insurance_policy_number=validated_data.get('insurance_policy_number', ''),
                referred_by_doctor=validated_data.get('referred_by_doctor', ''),
                referred_by_phone=validated_data.get('referred_by_phone', ''),
            )

            # Record audit event
            AuditLog.objects.create(
                actor_user_id=user_profile.supabase_user_id,
                actor_email=user_profile.email,
                action='PATIENT_SELF_REGISTERED',
                entity_type='PatientProfile',
                entity_id=str(patient_profile.id),
                branch=branch,
                new_values={'mrn': mrn, 'branch': branch.name},
            )
        else:
            patient_profile = user_profile.patient_profile

        return Response(
            PatientProfileSerializer(patient_profile).data,
            status=status.HTTP_201_CREATED if created else status.HTTP_200_OK
        )


class StaffProvisioningView(APIView):
    """
    Administrator-only endpoint for provisioning staff accounts.
    Strictly forbids public staff signup. Enforces branch assignment and role control server-side.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="Provision Staff Member (Admin Only)",
        request=StaffProvisioningSerializer,
        responses={201: StaffProfileSerializer},
    )
    @transaction.atomic
    def post(self, request):
        # 1. Authorization check: Super Admin, Platform Super Admin, Hospital Admin (own hospital), or HR Manager.
        requester_profile = resolve_user_profile(request)
        active_membership = getattr(request, 'active_membership', None)
        effective_role_name = (
            active_membership.role.name
            if (active_membership and active_membership.role)
            else (requester_profile.role.name if (requester_profile and requester_profile.role) else None)
        )
        is_authorized = request.user.is_superuser or effective_role_name in [
            RoleEnum.PLATFORM_SUPER_ADMIN,
            RoleEnum.SUPER_ADMIN,
            RoleEnum.HOSPITAL_ADMIN,
            RoleEnum.HR_MANAGER,
        ]

        if not is_authorized:
            ActivityLogService.record(
                action='STAFF_PROVISION_DENIED',
                entity_type='StaffProfile',
                module='USERS_ROLES',
                request=request,
                user_profile=requester_profile,
                status='DENIED',
                description='Unauthorized attempt to provision staff account. Only Super Admin, Hospital Admin, or HR Manager can provision staff.',
            )
            return Response(
                {'detail': 'Only Super Administrators, Hospital Administrators, or HR Managers can provision staff accounts.'},
                status=status.HTTP_403_FORBIDDEN
            )

        # 2. Validate input payload
        serializer = StaffProvisioningSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        email = data['email'].lower().strip()
        role_name = data['role']
        branch_id = data['branch_id']
        dept_id = data.get('department_id')

        branch = Branch.objects.select_related('hospital').get(id=branch_id)

        # Strict multi-hospital tenant boundary:
        # Hospital Admin & HR Manager can ONLY provision staff into their OWN hospital
        is_top_level_super = (
            request.user.is_superuser
            or getattr(request, 'is_platform_super_admin', False)
            or effective_role_name in (RoleEnum.PLATFORM_SUPER_ADMIN, RoleEnum.SUPER_ADMIN)
        )
        own_hospital_id = (
            active_membership.hospital_id
            if (active_membership and active_membership.hospital_id)
            else getattr(getattr(requester_profile, 'staff_profile', None), 'hospital_id', None)
        ) or getattr(request, 'active_hospital_id', None)

        if not is_top_level_super:
            if not own_hospital_id or str(branch.hospital_id) != str(own_hospital_id):
                return Response(
                    {'detail': 'Access Denied (Cross-Tenant Violation): You can only provision staff into branches belonging to your own hospital.'},
                    status=status.HTTP_403_FORBIDDEN
                )
            # Hospital Admin cannot create SUPER_ADMIN or PLATFORM_SUPER_ADMIN
            if role_name in (RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN):
                return Response(
                    {'detail': f"Hospital Administrators cannot assign top-level platform role '{role_name}'."},
                    status=status.HTTP_403_FORBIDDEN
                )

        department = Department.objects.get(id=dept_id) if dept_id else None
        if department and department.hospital_id and str(department.hospital_id) != str(branch.hospital_id):
            return Response(
                {'detail': 'Selected department does not belong to the target hospital.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Enforce HR Manager role assignment restrictions & branch scoping
        if not request.user.is_superuser and effective_role_name == RoleEnum.HR_MANAGER:
            if role_name not in HR_ASSIGNABLE_ROLES:
                ActivityLogService.record(
                    action='PRIVILEGE_ESCALATION_DENIED',
                    entity_type='StaffProfile',
                    module='USERS_ROLES',
                    request=request,
                    user_profile=requester_profile,
                    status='DENIED',
                    description=f"HR Manager attempted to assign restricted administrative role '{role_name}'.",
                )
                return Response(
                    {'detail': f"HR Managers can only assign approved operational roles and cannot assign '{role_name}'."},
                    status=status.HTTP_403_FORBIDDEN
                )
            hr_branch_id = (
                active_membership.branch_id
                if (active_membership and active_membership.branch_id)
                else getattr(getattr(requester_profile, 'staff_profile', None), 'branch_id', None)
            )
            if hr_branch_id and str(branch_id) != str(hr_branch_id):
                return Response(
                    {'detail': 'HR Managers can only provision staff within their assigned hospital branch.'},
                    status=status.HTTP_403_FORBIDDEN
                )

        role = Role.objects.get(name=role_name)

        # Generate employee ID: e.g. EMP-DOC-2026-0042
        prefix = 'DOC' if role.name == RoleEnum.DOCTOR else 'NUR' if role.name == RoleEnum.NURSE else 'STF'
        year = datetime.date.today().year
        count = StaffProfile.objects.count() + HospitalMembership.objects.count() + 1
        employee_id = f"EMP-{prefix}-{year}-{count:04d}"
        while (
            StaffProfile.objects.filter(employee_id=employee_id).exists()
            or HospitalMembership.objects.filter(employee_id=employee_id).exists()
        ):
            count += 1
            employee_id = f"EMP-{prefix}-{year}-{count:04d}"

        # Multi-Hospital Staff Support: if this user already works at another hospital,
        # attach an independent HospitalMembership for this hospital instead of rejecting!
        existing_user = UserProfile.objects.filter(email=email).first()
        if existing_user:
            if HospitalMembership.objects.filter(user_profile=existing_user, hospital=branch.hospital).exists():
                return Response(
                    {'email': [f'A staff member with this email already belongs to {branch.hospital.name}.']},
                    status=status.HTTP_400_BAD_REQUEST
                )
            membership = HospitalMembership.objects.create(
                hospital=branch.hospital,
                user_profile=existing_user,
                role=role,
                branch=branch,
                department=department,
                employee_id=employee_id,
                membership_status=MembershipStatus.ACTIVE,
                is_primary=False,
            )
            staff_profile = getattr(existing_user, 'staff_profile', None)
            if not staff_profile:
                staff_profile = StaffProfile.objects.create(
                    user_profile=existing_user,
                    hospital=branch.hospital,
                    branch=branch,
                    department=department,
                    employee_id=employee_id,
                    designation=data['designation'],
                    specialization=data.get('specialization', ''),
                    medical_license_number=data.get('medical_license_number', ''),
                    qualification=data.get('qualification', ''),
                    consultation_fee=data.get('consultation_fee', 0.00),
                    status=StaffStatus.ACTIVE,
                    is_on_duty=True,
                    joining_date=datetime.date.today(),
                )
            ActivityLogService.record(
                action='STAFF_MEMBERSHIP_ADDED',
                entity_type='HospitalMembership',
                entity_id=str(membership.id),
                module='USERS_ROLES',
                request=request,
                user_profile=requester_profile,
                branch=branch,
                new_values={
                    'employee_id': employee_id,
                    'email': email,
                    'hospital': branch.hospital.name,
                    'role': role.name,
                    'branch': branch.name,
                },
                description=f"Added existing staff account ({email}) to {branch.hospital.name} as {role.display_name} in {branch.name}.",
            )
            payload = StaffProfileSerializer(staff_profile).data
            payload['membership_id'] = str(membership.id)
            payload['multi_hospital_linked'] = True
            return Response(payload, status=status.HTTP_201_CREATED)

        # Normalize custom allowed modules (None = use role defaults; list = exact enabled modules)
        raw_allowed_modules = data.get('allowed_modules', None)
        custom_allowed_modules = (
            [str(m).upper().strip() for m in raw_allowed_modules if str(m).strip()]
            if raw_allowed_modules is not None
            else None
        )

        # 3. Provision Identity & Login Credentials in Supabase Auth + Django User
        from django.contrib.auth import get_user_model
        from apps.authentication.supabase_admin import (
            create_or_update_supabase_user,
            generate_secure_password,
        )

        staff_password = (data.get('password') or '').strip() or generate_secure_password('Merugu')
        supabase_uid, supabase_synced = create_or_update_supabase_user(
            email=email,
            password=staff_password,
            first_name=data['first_name'],
            last_name=data['last_name'],
            role=role.name,
        )

        DjangoUser = get_user_model()
        dj_user, _ = DjangoUser.objects.get_or_create(
            username=str(supabase_uid),
            defaults={
                'email': email,
                'first_name': data['first_name'],
                'last_name': data['last_name'],
                'is_active': True,
            },
        )
        dj_user.email = email
        dj_user.first_name = data['first_name']
        dj_user.last_name = data['last_name']
        dj_user.is_active = True
        dj_user.set_password(staff_password)
        dj_user.save()

        # 4. Create UserProfile
        user_profile = UserProfile.objects.create(
            supabase_user_id=supabase_uid,
            email=email,
            first_name=data['first_name'],
            last_name=data['last_name'],
            phone_number=data.get('phone_number', ''),
            role=role,
            is_verified=True,
            is_active=True,
        )

        # 5. Create StaffProfile
        staff_profile = StaffProfile.objects.create(
            user_profile=user_profile,
            hospital=branch.hospital,
            branch=branch,
            department=department,
            employee_id=employee_id,
            designation=data['designation'],
            specialization=data.get('specialization', ''),
            medical_license_number=data.get('medical_license_number', ''),
            qualification=data.get('qualification', ''),
            consultation_fee=data.get('consultation_fee', 0.00),
            status=StaffStatus.ACTIVE,
            is_on_duty=True,
            joining_date=datetime.date.today(),
            custom_allowed_modules=custom_allowed_modules,
        )

        # 6. Create Primary HospitalMembership binding this staff account to the hospital
        HospitalMembership.objects.create(
            hospital=branch.hospital,
            user_profile=user_profile,
            role=role,
            branch=branch,
            department=department,
            employee_id=employee_id,
            membership_status=MembershipStatus.ACTIVE,
            is_primary=True,
            custom_allowed_modules=custom_allowed_modules,
        )

        # 7. Record Audit Event via ActivityLogService
        ActivityLogService.record(
            action='STAFF_PROVISIONED',
            entity_type='StaffProfile',
            entity_id=str(staff_profile.id),
            module='USERS_ROLES',
            request=request,
            user_profile=requester_profile,
            branch=branch,
            new_values={
                'employee_id': employee_id,
                'email': email,
                'role': role.name,
                'branch': branch.name,
                'department': department.name if department else None,
                'allowed_modules': custom_allowed_modules,
            },
            description=f"Provisioned staff account {employee_id} ({email}) as {role.display_name} in {branch.name}.",
        )

        resp_payload = StaffProfileSerializer(staff_profile).data
        resp_payload['allowed_modules'] = (
            custom_allowed_modules if custom_allowed_modules is not None else get_default_role_modules(role.name)
        )
        resp_payload['generated_credentials'] = {
            'email': email,
            'password': staff_password,
            'employee_id': employee_id,
            'full_name': user_profile.full_name,
            'role': role.name,
            'hospital_name': branch.hospital.name,
            'supabase_synced': supabase_synced,
        }
        return Response(resp_payload, status=status.HTTP_201_CREATED)


class StaffDirectoryView(APIView):
    """
    Returns active clinical staff directory (e.g. Doctors, Surgeons)
    filterable by branch and department.
    """
    permission_classes = [IsAuthenticated]

    @extend_schema(
        summary="List Active Hospital Staff Directory",
        responses={200: StaffProfileSerializer(many=True)},
    )
    def get(self, request):
        qs = StaffProfile.objects.filter(
            status=StaffStatus.ACTIVE,
            user_profile__is_active=True
        ).select_related(
            'user_profile', 'user_profile__role', 'hospital', 'branch', 'department'
        )

        # Enforce strict multi-hospital tenant scoping: only show staff belonging to the active hospital
        active_hospital_id = getattr(request, 'active_hospital_id', None)
        if active_hospital_id and not getattr(request, 'is_platform_super_admin', False):
            qs = qs.filter(
                Q(hospital_id=active_hospital_id) |
                Q(
                    user_profile__hospital_memberships__hospital_id=active_hospital_id,
                    user_profile__hospital_memberships__membership_status=MembershipStatus.ACTIVE,
                )
            ).distinct()

        branch_id = request.query_params.get('branch_id')
        if branch_id:
            validate_branch_belongs_to_tenant(branch_id, request)
            if active_hospital_id and not getattr(request, 'is_platform_super_admin', False):
                qs = qs.filter(
                    Q(branch_id=branch_id) |
                    Q(
                        user_profile__hospital_memberships__hospital_id=active_hospital_id,
                        user_profile__hospital_memberships__branch_id=branch_id,
                        user_profile__hospital_memberships__membership_status=MembershipStatus.ACTIVE,
                    )
                ).distinct()
            else:
                qs = qs.filter(branch_id=branch_id)

        department_id = request.query_params.get('department_id')
        if department_id:
            qs = qs.filter(
                Q(department_id=department_id) |
                Q(user_profile__hospital_memberships__department_id=department_id)
            ).distinct()

        role = request.query_params.get('role')
        if role:
            if active_hospital_id and not getattr(request, 'is_platform_super_admin', False):
                qs = qs.filter(
                    Q(user_profile__role__name=role, hospital_id=active_hospital_id) |
                    Q(
                        user_profile__hospital_memberships__hospital_id=active_hospital_id,
                        user_profile__hospital_memberships__role__name=role,
                        user_profile__hospital_memberships__membership_status=MembershipStatus.ACTIVE,
                    )
                ).distinct()
            else:
                qs = qs.filter(user_profile__role__name=role)

        serializer = StaffProfileSerializer(qs, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class RoleListView(APIView):
    """
    Lists system roles for administration assignment.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        roles = Role.objects.filter(is_active=True).prefetch_related('permissions')
        return Response(RoleSerializer(roles, many=True).data, status=status.HTTP_200_OK)


class UserPreferencesView(APIView):
    """
    Retrieves and updates individual user preferences, including preferred language.
    Available to ALL authenticated users (staff, doctors, nurses, admins, patients).
    """
    permission_classes = [IsAuthenticated]

    SUPPORTED_LANGUAGES = ['en', 'te', 'hi', 'ta', 'kn']

    def get_user_profile(self, request):
        claims = getattr(request, 'supabase_claims', {})
        sub = claims.get('sub') or request.user.username
        try:
            return UserProfile.objects.get(supabase_user_id=sub)
        except (UserProfile.DoesNotExist, ValueError):
            email = getattr(request.user, 'email', '') or claims.get('email', '')
            if email:
                return UserProfile.objects.filter(email=email).first()
            return None

    def get(self, request):
        profile = self.get_user_profile(request)
        if not profile:
            return Response({
                'status': 'error',
                'error': 'UserProfile not found for current session.',
                'preferred_language': 'en',
            }, status=status.HTTP_404_NOT_FOUND)

        return Response({
            'status': 'success',
            'preferred_language': profile.preferred_language or 'en',
            'supported_languages': self.SUPPORTED_LANGUAGES,
        }, status=status.HTTP_200_OK)

    def patch(self, request):
        profile = self.get_user_profile(request)
        if not profile:
            return Response({
                'status': 'error',
                'error': 'UserProfile not found for current session.',
            }, status=status.HTTP_404_NOT_FOUND)

        lang = request.data.get('preferred_language') or request.data.get('language')
        if not lang or not isinstance(lang, str):
            return Response({
                'status': 'error',
                'error': 'preferred_language field is required.',
            }, status=status.HTTP_400_BAD_REQUEST)

        clean_lang = lang.lower().strip()
        if clean_lang not in self.SUPPORTED_LANGUAGES:
            return Response({
                'status': 'error',
                'error': f"Unsupported language '{lang}'. Supported codes: {', '.join(self.SUPPORTED_LANGUAGES)}",
            }, status=status.HTTP_400_BAD_REQUEST)

        profile.preferred_language = clean_lang
        profile.save(update_fields=['preferred_language', 'updated_at'])

        return Response({
            'status': 'success',
            'preferred_language': profile.preferred_language,
            'message': 'Language preference saved successfully.',
        }, status=status.HTTP_200_OK)

    def post(self, request):
        return self.patch(request)


class StaffDutyStatusToggleView(APIView):
    """
    Toggles or sets the active duty status (is_on_duty) for an authenticated staff member.
    Synchronizes across:
    1. StaffProfile.is_on_duty in PostgreSQL
    2. EmployeeAttendance (Daily Clock-In/Clock-Out)
    3. ActivityLog audit trail
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user_profile = resolve_user_profile(request)
        if not user_profile or not hasattr(user_profile, 'staff_profile'):
            return Response(
                {'error': 'Duty status can only be toggled for authenticated hospital staff members.'},
                status=status.HTTP_400_BAD_REQUEST
            )

        staff = user_profile.staff_profile
        requested_status = request.data.get('is_on_duty')
        if requested_status is None:
            target_status = not staff.is_on_duty
        else:
            target_status = bool(requested_status)

        staff.is_on_duty = target_status
        staff.save(update_fields=['is_on_duty', 'updated_at'])

        # Synchronize EmployeeAttendance
        try:
            from apps.operations_hr.models import EmployeeAttendance, AttendanceStatus
            from django.utils import timezone
            import datetime

            now = timezone.localtime()
            today = now.date()

            att, created = EmployeeAttendance.objects.get_or_create(
                staff=staff,
                date=today,
                defaults={
                    'clock_in': now.time() if target_status else None,
                    'status': AttendanceStatus.PRESENT if target_status else AttendanceStatus.ABSENT,
                    'approval_status': 'APPROVED'
                }
            )
            if not created:
                if target_status:
                    att.status = AttendanceStatus.PRESENT
                    if not att.clock_in:
                        att.clock_in = now.time()
                else:
                    att.clock_out = now.time()
                    if att.clock_in:
                        t_in = datetime.datetime.combine(today, att.clock_in)
                        t_out = datetime.datetime.combine(today, att.clock_out)
                        diff = (t_out - t_in).total_seconds() / 3600.0
                        if diff > 0:
                            att.total_hours_worked = round(diff, 2)
                att.save()
        except Exception as e:
            logger.warning(f"Could not synchronize EmployeeAttendance on duty toggle: {e}")

        # Record activity log audit event
        try:
            ActivityLogService.record(
                action='STAFF_DUTY_STATUS_CHANGED',
                entity_type='StaffProfile',
                entity_id=str(staff.id),
                details={
                    'employee_id': staff.employee_id,
                    'is_on_duty': target_status,
                    'actor_email': getattr(request.user, 'email', '')
                },
                user=request.user
            )
        except Exception:
            pass

        return Response({
            'success': True,
            'is_on_duty': staff.is_on_duty,
            'staff_profile': StaffProfileSerializer(staff).data,
            'message': f"Duty status updated to {'On Duty' if staff.is_on_duty else 'Off Duty'}."
        }, status=status.HTTP_200_OK)

    def patch(self, request):
        return self.post(request)

    def get(self, request):
        user_profile = resolve_user_profile(request)
        if not user_profile or not hasattr(user_profile, 'staff_profile'):
            return Response(
                {'error': 'Only hospital staff have a duty status.'},
                status=status.HTTP_400_BAD_REQUEST
            )
        staff = user_profile.staff_profile
        return Response({
            'is_on_duty': staff.is_on_duty,
            'employee_id': staff.employee_id,
            'staff_profile': StaffProfileSerializer(staff).data
        }, status=status.HTTP_200_OK)


class LogoutSessionView(APIView):
    """
    Server-side session termination endpoint.
    Immediately revokes all active JWTs issued at or before sign-out time for the authenticated user
    so shared hospital workstations cannot reuse an old session token after sign-out.
    """
    permission_classes = [IsAuthenticated]

    def post(self, request):
        import time
        from django.core.cache import cache

        claims = getattr(request, 'supabase_claims', {})
        sub = str(claims.get('sub') or getattr(request.user, 'username', ''))
        if sub:
            cache.set(f"hms_session_revoked_before:{sub}", int(time.time()), timeout=86400)

        try:
            prof = resolve_user_profile(request)
            ActivityLogService.record(
                action='USER_SIGNED_OUT',
                entity_type='Session',
                entity_id=sub,
                module='SETTINGS_AUDIT',
                request=request,
                user_profile=prof,
                description='User signed out and server-side session was revoked.',
            )
        except Exception:
            pass

        return Response({'status': 'signed_out', 'message': 'Session terminated on server.'}, status=status.HTTP_200_OK)


class ChangePasswordView(APIView):
    """
    Self-service password change for any authenticated staff / admin user.
    Verifies current password, updates Supabase Auth & Django User password,
    and records an immutable security audit event (without logging raw passwords).
    """
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        import json
        import urllib.request
        import urllib.error
        from django.contrib.auth import get_user_model
        from apps.authentication.models import SecurityAuditEvent, SecurityEventType
        from apps.authentication.supabase_admin import reset_supabase_user_password

        current_password = (request.data.get('current_password') or '').strip()
        new_password = (request.data.get('new_password') or '').strip()
        confirm_password = (request.data.get('confirm_password') or '').strip()

        if not current_password or not new_password:
            return Response({'error': 'Current password and new password are required.'}, status=status.HTTP_400_BAD_REQUEST)
        if len(new_password) < 8:
            return Response({'error': 'New password must be at least 8 characters long.'}, status=status.HTTP_400_BAD_REQUEST)
        if confirm_password and new_password != confirm_password:
            return Response({'error': 'New password and confirm password do not match.'}, status=status.HTTP_400_BAD_REQUEST)
        if current_password == new_password:
            return Response({'error': 'New password must be different from your current password.'}, status=status.HTTP_400_BAD_REQUEST)

        prof = resolve_user_profile(request)
        if not prof:
            return Response({'error': 'Authenticated user profile not found.'}, status=status.HTTP_404_NOT_FOUND)

        # Verify current password against Supabase Auth (preferred) or Django User
        verified = False
        supabase_url = (getattr(settings, 'SUPABASE_URL', '') or '').rstrip('/')
        pub_key = getattr(settings, 'SUPABASE_PUBLISHABLE_KEY', '') or ''
        if supabase_url and pub_key and not supabase_url.startswith('https://placeholder'):
            try:
                verify_req = urllib.request.Request(
                    f"{supabase_url}/auth/v1/token?grant_type=password",
                    data=json.dumps({'email': prof.email, 'password': current_password}).encode('utf-8'),
                    headers={'apikey': pub_key, 'Content-Type': 'application/json'},
                    method='POST',
                )
                with urllib.request.urlopen(verify_req, timeout=15) as resp:
                    if 200 <= resp.status < 300:
                        verified = True
            except urllib.error.HTTPError:
                verified = False
            except Exception:
                verified = False

        DjangoUser = get_user_model()
        dj_user = (
            DjangoUser.objects.filter(username=str(prof.supabase_user_id)).first()
            or DjangoUser.objects.filter(email__iexact=prof.email).first()
        )
        if not verified and dj_user and dj_user.check_password(current_password):
            verified = True

        if not verified:
            return Response({'error': 'Current password is incorrect.'}, status=status.HTTP_400_BAD_REQUEST)

        supabase_synced = reset_supabase_user_password(prof.supabase_user_id, new_password, email=prof.email)
        if dj_user:
            dj_user.set_password(new_password)
            dj_user.save()

        try:
            SecurityAuditEvent.objects.create(
                event_type=SecurityEventType.PASSWORD_RESET_REQUESTED,
                actor_email=prof.email,
                target_user_id=prof.supabase_user_id,
                target_user_email=prof.email,
                details={'self_service_password_change': True, 'supabase_synced': supabase_synced},
            )
            ActivityLogService.record(
                action='PASSWORD_CHANGED',
                entity_type='UserProfile',
                entity_id=str(prof.id),
                module='SETTINGS_AUDIT',
                request=request,
                user_profile=prof,
                description='User changed their account password.',
            )
        except Exception:
            pass

        return Response(
            {
                'status': 'password_changed',
                'supabase_synced': supabase_synced,
                'message': 'Password updated successfully. Please use your new password on next sign-in.',
            },
            status=status.HTTP_200_OK,
        )

