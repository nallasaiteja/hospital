from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework import status
from drf_spectacular.utils import extend_schema, OpenApiResponse
from apps.core.models import Hospital, Branch
from apps.core.serializers import HospitalSerializer, BranchSerializer


class SystemInfoView(APIView):
    """Returns basic system environment and active tenant regional settings."""
    permission_classes = [AllowAny]

    def get(self, request):
        hospital = getattr(request, 'active_hospital', None) or Hospital.objects.filter(is_active=True).first()
        return Response({
            'name': hospital.name if hospital else 'AURA Multi-Specialty Hospital',
            'hospital_id': str(hospital.id) if hospital else None,
            'version': '2.0.0-saas',
            'status': 'online',
            'timezone': hospital.timezone if hospital else 'Asia/Kolkata',
            'default_currency': hospital.currency if hospital else 'INR',
        })


class BranchListView(APIView):
    """
    Returns active hospital branches with their assigned clinical departments.
    Strictly scoped to the authenticated user's active hospital tenant.
    """
    permission_classes = [AllowAny]

    @extend_schema(
        summary="List Active Hospital Branches",
        responses={200: BranchSerializer(many=True)},
    )
    def get(self, request):
        from apps.core.tenant_middleware import resolve_active_tenant_for_request
        branches = Branch.objects.filter(is_active=True).prefetch_related('departments').select_related('hospital')
        if request.user and request.user.is_authenticated:
            active_hospital = resolve_active_tenant_for_request(request, require_active_hospital=False)
            if active_hospital and not getattr(request, 'is_platform_super_admin', False):
                branches = branches.filter(hospital_id=active_hospital.id)
        else:
            # Unauthenticated public landing/registration: only expose active tenant #1 or requested hospital_code
            hosp_code = request.query_params.get('hospital_code')
            if hosp_code:
                branches = branches.filter(hospital__code=hosp_code, hospital__status='ACTIVE')
            else:
                first_hosp = Hospital.objects.filter(is_active=True, status='ACTIVE').order_by('created_at').first()
                if first_hosp:
                    branches = branches.filter(hospital_id=first_hosp.id)
        serializer = BranchSerializer(branches, many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)


class PatientListView(APIView):
    """
    Returns registered patients with search filtering strictly scoped to the active hospital tenant
    and verified role/module permissions.
    """
    permission_classes = [IsAuthenticated]
    rbac_module = 'PATIENTS'

    def get(self, request):
        from apps.authentication.models import PatientProfile, RoleEnum
        from apps.authentication.permissions import resolve_user_profile
        from apps.authentication.rbac_matrix import get_effective_module_permissions
        from apps.authentication.serializers import PatientProfileSerializer
        from apps.core.tenant_queryset import filter_queryset_by_tenant, validate_branch_belongs_to_tenant
        from django.db.models import Q

        prof = resolve_user_profile(request)
        if not prof or not prof.role:
            return Response({'error': 'Access denied: authenticated user profile and role required.'}, status=status.HTTP_403_FORBIDDEN)

        active_membership = getattr(request, 'active_membership', None)
        role_name = (
            active_membership.role.name
            if (active_membership and active_membership.role)
            else prof.role.name
        )

        # Patients may only ever read their own patient record
        if role_name == RoleEnum.PATIENT:
            own_qs = PatientProfile.objects.select_related('user_profile', 'primary_branch', 'hospital').filter(user_profile=prof)
            return Response(PatientProfileSerializer(own_qs, many=True).data, status=status.HTTP_200_OK)

        # Verify role + custom module permission for PATIENTS
        custom_mods = None
        if active_membership and active_membership.custom_allowed_modules is not None:
            custom_mods = active_membership.custom_allowed_modules
        elif hasattr(prof, 'staff_profile') and prof.staff_profile and prof.staff_profile.custom_allowed_modules is not None:
            custom_mods = prof.staff_profile.custom_allowed_modules

        eff_perms = get_effective_module_permissions(role_name, custom_mods)
        if 'PATIENTS' not in eff_perms and not getattr(request.user, 'is_superuser', False):
            return Response(
                {'error': 'Access denied: your role does not have permission to view patient records.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        # Require verified hospital membership for non-platform super admins
        if not getattr(request, 'is_platform_super_admin', False) and not getattr(request, 'active_hospital_id', None):
            return Response(
                {'error': 'Access denied: verified hospital membership is required to access patient records.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        qs = PatientProfile.objects.select_related('user_profile', 'primary_branch', 'hospital').all()
        qs = filter_queryset_by_tenant(qs, request)

        search = request.query_params.get('search')
        branch_id = request.query_params.get('branch_id')

        if branch_id:
            validate_branch_belongs_to_tenant(branch_id, request)
            qs = qs.filter(primary_branch_id=branch_id)
        if search:
            qs = qs.filter(
                Q(medical_record_number__icontains=search) |
                Q(user_profile__first_name__icontains=search) |
                Q(user_profile__last_name__icontains=search) |
                Q(user_profile__phone_number__icontains=search)
            )

        serializer = PatientProfileSerializer(qs[:50], many=True)
        return Response(serializer.data, status=status.HTTP_200_OK)

