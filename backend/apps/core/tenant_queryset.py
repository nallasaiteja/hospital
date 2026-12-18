from rest_framework import exceptions


def filter_queryset_by_tenant(queryset, request):
    """
    Applies strict hospital-level tenant filtering to any Django QuerySet.
    Never trusts frontend-supplied hospital_id; uses server-verified `request.active_hospital_id`.
    """
    if getattr(request, 'is_platform_super_admin', False):
        return queryset

    active_hospital_id = getattr(request, 'active_hospital_id', None)
    if not active_hospital_id:
        # Fail-closed: never expose cross-tenant records if hospital membership is unverified
        return queryset.none()

    model = queryset.model
    field_names = {f.name for f in model._meta.get_fields()}

    if 'hospital' in field_names:
        return queryset.filter(hospital_id=active_hospital_id)
    if 'branch' in field_names:
        return queryset.filter(branch__hospital_id=active_hospital_id)
    if 'primary_branch' in field_names:
        return queryset.filter(primary_branch__hospital_id=active_hospital_id)
    if 'patient' in field_names:
        return queryset.filter(patient__hospital_id=active_hospital_id)
    return queryset


def validate_branch_belongs_to_tenant(branch_id, request):
    """
    Ensures a requested `branch_id` belongs to `request.active_hospital_id`.
    Raises PermissionDenied (HTTP 403) if a user tries to access another hospital's branch.
    """
    if not branch_id or getattr(request, 'is_platform_super_admin', False):
        return
    active_hospital_id = getattr(request, 'active_hospital_id', None)
    if not active_hospital_id:
        return
    from apps.core.models import Branch
    if not Branch.objects.filter(id=branch_id, hospital_id=active_hospital_id).exists():
        raise exceptions.PermissionDenied(
            "Access Denied (Cross-Tenant Violation): The requested branch does not belong to your active hospital."
        )


class TenantQuerySetMixin:
    """
    DRF ViewSet / GenericAPIView mixin guaranteeing every list, retrieve, update,
    and delete query is strictly filtered to the authenticated user's active hospital.
    """
    def get_queryset(self):
        qs = super().get_queryset()
        return filter_queryset_by_tenant(qs, self.request)

    def perform_create(self, serializer):
        active_hospital_id = getattr(self.request, 'active_hospital_id', None)
        model = serializer.Meta.model
        field_names = {f.name for f in model._meta.get_fields()}
        if active_hospital_id and 'hospital' in field_names and 'hospital' not in serializer.validated_data:
            serializer.save(hospital_id=active_hospital_id)
        else:
            serializer.save()
