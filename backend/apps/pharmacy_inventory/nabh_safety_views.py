"""
NABH Core Medication Safety APIs:
- MOM.1a / MOM.2c: High-Alert, LASA & Emergency Medication Flagging
- MOM.4a: Emergency Medications & Crash Cart Inventory Management
- MOM.4b: Medication Errors, Near Misses & Adverse Drug Reactions (Pharmacovigilance)
"""
import uuid
from datetime import date
from django.db.models import Count
from django.utils import timezone
from rest_framework import serializers, status, views, viewsets
from rest_framework.decorators import action
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.authentication.permissions import IsStaffMember, resolve_user_profile
from apps.core.activity_log_service import ActivityLogService
from apps.core.models import Branch
from .models import (
    Medicine,
    CrashCartInventory,
    MedicationErrorReport,
)


def _get_staff_and_hospital(request):
    prof = resolve_user_profile(request)
    staff = getattr(prof, 'staff_profile', None) if prof else None
    hospital = getattr(request, 'active_hospital', None) or (staff.hospital if staff else None)
    return staff, hospital


class CrashCartInventorySerializer(serializers.ModelSerializer):
    medicine_name = serializers.CharField(source='medicine.brand_name', read_only=True)
    medicine_generic = serializers.CharField(source='medicine.generic_name', read_only=True)
    medicine_strength = serializers.CharField(source='medicine.strength', read_only=True)
    is_high_alert = serializers.BooleanField(source='medicine.is_high_alert', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    last_checked_by_name = serializers.CharField(source='last_checked_by.user_profile.full_name', read_only=True)

    class Meta:
        model = CrashCartInventory
        fields = '__all__'
        read_only_fields = ['hospital', 'last_checked_by', 'last_checked_at']


class MedicationErrorReportSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    medicine_name = serializers.CharField(source='medicine.brand_name', read_only=True)
    reported_by_name = serializers.CharField(source='reported_by.user_profile.full_name', read_only=True)
    reviewed_by_name = serializers.CharField(source='reviewed_by.user_profile.full_name', read_only=True)

    class Meta:
        model = MedicationErrorReport
        fields = '__all__'
        read_only_fields = ['hospital', 'report_number', 'reported_by']


class CrashCartInventoryViewSet(viewsets.ModelViewSet):
    """
    NABH MOM.4a: Manages Emergency Medications & Crash Carts across ER, ICU, OT, and Wards.
    """
    serializer_class = CrashCartInventorySerializer
    permission_classes = [IsAuthenticated, IsStaffMember]

    def get_queryset(self):
        _, hospital = _get_staff_and_hospital(self.request)
        qs = CrashCartInventory.objects.select_related(
            'medicine', 'branch', 'last_checked_by__user_profile'
        )
        if hospital:
            qs = qs.filter(hospital=hospital)
        cart_code = self.request.query_params.get('cart_code')
        location = self.request.query_params.get('location')
        status_f = self.request.query_params.get('status')
        if cart_code:
            qs = qs.filter(cart_code__icontains=cart_code)
        if location:
            qs = qs.filter(location_name__icontains=location)
        if status_f:
            qs = qs.filter(status=status_f)
        return qs

    @staticmethod
    def _compute_status(current_qty: int, par_qty: int, expiry_date):
        if expiry_date and expiry_date <= date.today():
            return 'EXPIRED'
        if current_qty <= 0:
            return 'NEEDS_REPLENISHMENT'
        if current_qty < par_qty:
            return 'LOW_STOCK'
        return 'READY'

    def perform_create(self, serializer):
        staff, hospital = _get_staff_and_hospital(self.request)
        branch = serializer.validated_data.get('branch') or (staff.branch if staff else Branch.objects.first())
        cur = serializer.validated_data.get('current_quantity', 0)
        par = serializer.validated_data.get('par_quantity', 10)
        exp = serializer.validated_data.get('expiry_date')
        computed = self._compute_status(cur, par, exp)
        obj = serializer.save(
            hospital=hospital or (branch.hospital if branch else None),
            branch=branch,
            status=computed,
            last_checked_by=staff,
            last_checked_at=timezone.now(),
        )
        # Ensure medicine is flagged as emergency med
        if obj.medicine and not obj.medicine.is_emergency_med:
            obj.medicine.is_emergency_med = True
            obj.medicine.save(update_fields=['is_emergency_med'])

    @action(detail=True, methods=['post'], url_path='restock')
    def restock(self, request, pk=None):
        entry = self.get_object()
        staff, _ = _get_staff_and_hospital(request)
        added = int(request.data.get('quantity_added', 0))
        new_qty = int(request.data.get('new_quantity', entry.current_quantity + max(0, added)))
        if request.data.get('batch_number'):
            entry.batch_number = str(request.data['batch_number']).strip()
        if request.data.get('expiry_date'):
            entry.expiry_date = date.fromisoformat(str(request.data['expiry_date']))
        if request.data.get('seal_number'):
            entry.seal_number = str(request.data['seal_number']).strip()
        entry.current_quantity = max(0, new_qty)
        entry.status = self._compute_status(entry.current_quantity, entry.par_quantity, entry.expiry_date)
        entry.last_checked_by = staff
        entry.last_checked_at = timezone.now()
        entry.save()

        ActivityLogService.record(
            action='CRASH_CART_RESTOCKED',
            entity_type='CrashCartInventory',
            entity_id=str(entry.id),
            module='PHARMACY',
            request=request,
            branch=entry.branch,
            new_values={'cart_code': entry.cart_code, 'quantity': entry.current_quantity, 'status': entry.status},
        )
        return Response(CrashCartInventorySerializer(entry).data)


class MedicationErrorReportViewSet(viewsets.ModelViewSet):
    """
    NABH MOM.4b: Medication Errors, Near Misses & Adverse Drug Reactions (Pharmacovigilance).
    """
    serializer_class = MedicationErrorReportSerializer
    permission_classes = [IsAuthenticated, IsStaffMember]

    def get_queryset(self):
        _, hospital = _get_staff_and_hospital(self.request)
        qs = MedicationErrorReport.objects.select_related(
            'patient__user_profile', 'medicine', 'reported_by__user_profile', 'reviewed_by__user_profile'
        )
        if hospital:
            qs = qs.filter(hospital=hospital)
        event_type = self.request.query_params.get('event_type')
        severity = self.request.query_params.get('severity')
        status_f = self.request.query_params.get('status')
        if event_type:
            qs = qs.filter(event_type=event_type)
        if severity:
            qs = qs.filter(severity=severity)
        if status_f:
            qs = qs.filter(status=status_f)
        return qs

    def perform_create(self, serializer):
        staff, hospital = _get_staff_and_hospital(self.request)
        branch = serializer.validated_data.get('branch') or (staff.branch if staff else None)
        rep_num = f"PVG-{timezone.now().strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        med = serializer.validated_data.get('medicine')
        med_text = serializer.validated_data.get('medicine_name_text') or (med.brand_name if med else '')
        obj = serializer.save(
            hospital=hospital or (branch.hospital if branch else None),
            branch=branch,
            report_number=rep_num,
            medicine_name_text=med_text,
            reported_by=staff,
        )
        ActivityLogService.record(
            action='MEDICATION_ERROR_REPORTED',
            entity_type='MedicationErrorReport',
            entity_id=str(obj.id),
            module='PHARMACY',
            request=self.request,
            branch=branch,
            new_values={'report_number': rep_num, 'event_type': obj.event_type, 'severity': obj.severity},
        )

    @action(detail=False, methods=['get'], url_path='analytics')
    def analytics(self, request):
        qs = self.get_queryset()
        return Response({
            'total_reports': qs.count(),
            'by_event_type': list(qs.values('event_type').annotate(count=Count('id'))),
            'by_severity': list(qs.values('severity').annotate(count=Count('id'))),
            'by_stage': list(qs.values('stage').annotate(count=Count('id'))),
            'by_status': list(qs.values('status').annotate(count=Count('id'))),
        })


class MedicineSafetyFlagsView(views.APIView):
    """
    NABH MOM.1a / MOM.2c: Update High-Alert, LASA, and Emergency flags on a Medicine record.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    def patch(self, request, pk):
        med = Medicine.objects.filter(id=pk).first()
        if not med:
            return Response({'error': 'Medicine not found.'}, status=status.HTTP_404_NOT_FOUND)

        for field in ['is_high_alert', 'is_lasa', 'is_emergency_med']:
            if field in request.data:
                setattr(med, field, bool(request.data[field]))
        if 'high_risk_category' in request.data:
            med.high_risk_category = str(request.data['high_risk_category'] or '').strip()[:50]
        if 'lasa_lookalike_note' in request.data:
            med.lasa_lookalike_note = str(request.data['lasa_lookalike_note'] or '').strip()[:255]
        med.save()

        ActivityLogService.record(
            action='MEDICINE_SAFETY_FLAGS_UPDATED',
            entity_type='Medicine',
            entity_id=str(med.id),
            module='PHARMACY',
            request=request,
            new_values={
                'is_high_alert': med.is_high_alert,
                'is_lasa': med.is_lasa,
                'is_emergency_med': med.is_emergency_med,
                'high_risk_category': med.high_risk_category,
            },
        )
        return Response({
            'id': str(med.id),
            'brand_name': med.brand_name,
            'generic_name': med.generic_name,
            'strength': med.strength,
            'is_high_alert': med.is_high_alert,
            'is_lasa': med.is_lasa,
            'is_emergency_med': med.is_emergency_med,
            'high_risk_category': med.high_risk_category,
            'lasa_lookalike_note': med.lasa_lookalike_note,
        })
