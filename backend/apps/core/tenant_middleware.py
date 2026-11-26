import uuid
import logging
from django.core.exceptions import ValidationError
from django.utils import timezone
from rest_framework import exceptions
from apps.core.models import Hospital, HospitalStatus
from apps.core.tenant_context import set_tenant_context, reset_tenant_context

logger = logging.getLogger(__name__)


def _parse_uuid(val):
    if not val:
        return None
    try:
        return uuid.UUID(str(val).strip())
    except (ValueError, TypeError, ValidationError):
        return None


def get_user_active_memberships(user_profile):
    """
    Returns all ACTIVE HospitalMembership rows for a UserProfile.
    Falls back to synthesizing/reading StaffProfile or PatientProfile linkage
    so legacy single-hospital records continue working seamlessly.
    """
    from apps.authentication.models import HospitalMembership, MembershipStatus

    memberships = list(
        HospitalMembership.objects.select_related(
            'hospital', 'hospital__subscription_plan', 'role', 'branch', 'department'
        )
        .prefetch_related('role__permissions')
        .filter(user_profile=user_profile, membership_status=MembershipStatus.ACTIVE)
        .order_by('-is_primary', 'hospital__name')
    )
    return memberships


def resolve_active_tenant_for_request(request, require_active_hospital=True):
    """
    Server-side tenant resolution & validation.
    NEVER trusts X-Hospital-ID without verifying an ACTIVE HospitalMembership
    (or legacy StaffProfile/PatientProfile binding).
    Populates:
      - request.active_hospital
      - request.active_hospital_id
      - request.active_membership
      - request.active_role_name
      - request.is_platform_super_admin
    Also applies PostgreSQL RLS session variables via set_tenant_context().
    """
    if getattr(request, '_tenant_resolved', False):
        return getattr(request, 'active_hospital', None)

    from apps.authentication.models import RoleEnum
    from apps.authentication.permissions import resolve_user_profile

    request.active_hospital = None
    request.active_hospital_id = None
    request.active_membership = None
    request.active_role_name = None
    request.is_platform_super_admin = False

    if not (getattr(request, 'user', None) and request.user.is_authenticated):
        request._tenant_resolved = True
        return None

    user_profile = resolve_user_profile(request)
    if not user_profile:
        if getattr(request.user, 'is_superuser', False):
            request.is_platform_super_admin = True
            request.active_role_name = RoleEnum.PLATFORM_SUPER_ADMIN
            set_tenant_context(user_id=request.user.username, is_platform_admin=True)
        request._tenant_resolved = True
        return None

    # Platform Super Admin check
    if user_profile.role and user_profile.role.name == RoleEnum.PLATFORM_SUPER_ADMIN:
        request.is_platform_super_admin = True
        request.active_role_name = RoleEnum.PLATFORM_SUPER_ADMIN
        set_tenant_context(user_id=user_profile.supabase_user_id, is_platform_admin=True)
        request._tenant_resolved = True
        return None

    requested_hospital_raw = request.headers.get('X-Hospital-ID') or request.META.get('HTTP_X_HOSPITAL_ID')
    requested_hospital_uuid = _parse_uuid(requested_hospital_raw)
    if requested_hospital_raw and not requested_hospital_uuid:
        raise exceptions.PermissionDenied("Invalid X-Hospital-ID header format.")

    memberships = get_user_active_memberships(user_profile)
    selected_membership = None
    selected_hospital = None

    if memberships:
        if requested_hospital_uuid:
            for m in memberships:
                if m.hospital_id == requested_hospital_uuid:
                    selected_membership = m
                    selected_hospital = m.hospital
                    break
            if not selected_membership:
                raise exceptions.PermissionDenied(
                    "Access Denied: You do not hold an active membership in the requested hospital."
                )
        else:
            selected_membership = memberships[0]
            selected_hospital = selected_membership.hospital
    else:
        # Backward compatibility for legacy single-hospital profiles without explicit HospitalMembership rows
        staff = getattr(user_profile, 'staff_profile', None)
        patient = getattr(user_profile, 'patient_profile', None)
        if staff and staff.hospital_id:
            selected_hospital = staff.hospital
        elif patient and patient.hospital_id:
            selected_hospital = patient.hospital
        elif patient and patient.primary_branch_id:
            selected_hospital = patient.primary_branch.hospital

        if requested_hospital_uuid:
            if not selected_hospital or selected_hospital.id != requested_hospital_uuid:
                raise exceptions.PermissionDenied(
                    "Access Denied: You are not authorized to access the requested hospital."
                )

    if selected_hospital and require_active_hospital:
        if selected_hospital.status in (HospitalStatus.SUSPENDED, HospitalStatus.INACTIVE) or not selected_hospital.is_active:
            raise exceptions.PermissionDenied(
                f"Access Suspended: Hospital '{selected_hospital.name}' is currently {selected_hospital.status.lower()}. "
                f"Please contact platform support."
            )

    request.active_hospital = selected_hospital
    request.active_hospital_id = selected_hospital.id if selected_hospital else None
    request.active_membership = selected_membership
    request.active_role_name = (
        selected_membership.role.name
        if (selected_membership and selected_membership.role)
        else (user_profile.role.name if user_profile.role else None)
    )

    # Apply thread/contextvar + PostgreSQL RLS session vars
    set_tenant_context(
        hospital_id=request.active_hospital_id,
        user_id=user_profile.supabase_user_id,
        membership=selected_membership,
        is_platform_admin=False,
    )
    request._tenant_resolved = True
    return selected_hospital


def check_hospital_module_entitlement(hospital, module_code: str):
    """
    Validates that the hospital's active subscription plan entitles it to use `module_code`.
    Returns (allowed: bool, reason: str | None).
    """
    if not hospital or not module_code:
        return True, None
    from apps.saas_platform.models import HospitalSubscription, SubscriptionStatus

    sub = (
        HospitalSubscription.objects.select_related('plan')
        .filter(hospital=hospital)
        .order_by('-start_date', '-created_at')
        .first()
    )
    if not sub:
        # Backward compatible: if no subscription row exists (e.g. unit test), check hospital.subscription_plan
        plan = getattr(hospital, 'subscription_plan', None)
        if not plan:
            return True, None
        modules = plan.enabled_modules or []
        if not modules or '*' in modules or module_code.upper() in [m.upper() for m in modules]:
            return True, None
        return False, f"Module '{module_code}' is not included in your current subscription plan ({plan.name})."

    if sub.status in (SubscriptionStatus.SUSPENDED, SubscriptionStatus.CANCELLED, SubscriptionStatus.EXPIRED):
        return False, f"Hospital subscription is {sub.status.lower()}. Please renew to restore module access."

    if sub.expiry_date and sub.expiry_date < timezone.localdate() and sub.status != SubscriptionStatus.ACTIVE:
        return False, "Hospital subscription has expired. Please renew to continue."

    if not sub.is_module_enabled(module_code):
        return False, f"Module '{module_code}' is not enabled on your '{sub.plan.name}' subscription plan."

    return True, None


class TenantContextMiddleware:
    """
    Ensures tenant context variables are cleanly initialized and reset on every HTTP request,
    preventing any cross-request tenant leakage.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        tokens = set_tenant_context(hospital_id=None, user_id=None, membership=None, is_platform_admin=False)
        try:
            response = self.get_response(request)
            return response
        finally:
            reset_tenant_context(tokens)


_DRF_GUARD_INSTALLED = False


def install_global_drf_tenant_guard():
    """
    Guarantees that TenantIsolationPermission runs on EVERY DRF APIView/ViewSet,
    even when a view explicitly overrides `permission_classes = [IsAuthenticated]`.
    """
    global _DRF_GUARD_INSTALLED
    if _DRF_GUARD_INSTALLED:
        return
    from rest_framework.views import APIView
    from apps.authentication.permissions import TenantIsolationPermission

    orig_check_permissions = APIView.check_permissions
    orig_check_object_permissions = APIView.check_object_permissions
    tenant_perm = TenantIsolationPermission()

    def wrapped_check_permissions(self, request):
        orig_check_permissions(self, request)
        if not tenant_perm.has_permission(request, self):
            self.permission_denied(request, message=getattr(tenant_perm, 'message', None))

    def wrapped_check_object_permissions(self, request, obj):
        orig_check_object_permissions(self, request, obj)
        if not tenant_perm.has_object_permission(request, self, obj):
            self.permission_denied(request, message=getattr(tenant_perm, 'message', None))

    APIView.check_permissions = wrapped_check_permissions
    APIView.check_object_permissions = wrapped_check_object_permissions
    _DRF_GUARD_INSTALLED = True
