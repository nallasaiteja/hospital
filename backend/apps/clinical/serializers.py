from django.utils import timezone
from rest_framework import serializers
from .models import (
    DoctorSchedule, DoctorLeave, Appointment, EmergencyEncounter,
    Ward, Bed, InpatientAdmission, PatientTransfer, DailyProgressNote,
    OperatingTheatre, SurgicalCase, LabTestCatalogue,
    LabOrder, LabOrderItem, RadiologyOrder, DutyRoster,
    ExternalDiagnosticProvider, LabSample, DiagnosticReport,
    CriticalAlertNotification, DiagnosticEquipment,
    EquipmentTransmissionLog, HL7TransmissionLog,
    ConsultationAddendum, ClinicalReferral, MedicalDocument, DoctorNotification
)
from apps.authentication.models import PatientProfile, StaffProfile
from apps.core.models import Branch, Department


class DoctorScheduleSerializer(serializers.ModelSerializer):
    doctor_name = serializers.CharField(source='doctor.user_profile.full_name', read_only=True)

    class Meta:
        model = DoctorSchedule
        fields = '__all__'


class DoctorLeaveSerializer(serializers.ModelSerializer):
    doctor_name = serializers.CharField(source='doctor.user_profile.full_name', read_only=True)

    class Meta:
        model = DoctorLeave
        fields = '__all__'


class AppointmentSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    patient_phone = serializers.CharField(source='patient.user_profile.phone_number', read_only=True)
    patient_gender = serializers.CharField(source='patient.gender', read_only=True)
    patient_blood_group = serializers.CharField(source='patient.blood_group', read_only=True)
    patient_allergies = serializers.ListField(source='patient.allergies', read_only=True)
    doctor_name = serializers.CharField(source='doctor.user_profile.full_name', read_only=True)
    doctor_specialization = serializers.CharField(source='doctor.specialization', read_only=True)
    doctor_fee = serializers.DecimalField(source='doctor.consultation_fee', max_digits=10, decimal_places=2, read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)
    invoice_status = serializers.CharField(source='invoice.status', read_only=True)
    paid_amount = serializers.DecimalField(source='invoice.paid_amount', max_digits=12, decimal_places=2, read_only=True)
    receipt_number = serializers.SerializerMethodField()
    payment_method = serializers.SerializerMethodField()
    transaction_reference = serializers.SerializerMethodField()
    processed_by_name = serializers.SerializerMethodField()
    lounge_waiting_count = serializers.SerializerMethodField()
    serving_token = serializers.SerializerMethodField()
    tokens_ahead = serializers.SerializerMethodField()

    class Meta:
        model = Appointment
        fields = '__all__'

    def _get_latest_payment(self, obj):
        inv = getattr(obj, 'invoice', None)
        if not inv:
            return None
        return inv.payments.select_related('received_by__user_profile', 'receipt').order_by('-payment_date').first()

    def get_receipt_number(self, obj):
        pay = self._get_latest_payment(obj)
        if pay and hasattr(pay, 'receipt') and pay.receipt:
            return pay.receipt.receipt_number
        return None

    def get_payment_method(self, obj):
        pay = self._get_latest_payment(obj)
        if not pay:
            return None
        return 'ONLINE' if pay.payment_method == 'ONLINE_GATEWAY' else pay.payment_method

    def get_transaction_reference(self, obj):
        pay = self._get_latest_payment(obj)
        return pay.transaction_reference if pay else None

    def get_processed_by_name(self, obj):
        pay = self._get_latest_payment(obj)
        if pay and pay.received_by and pay.received_by.user_profile:
            return pay.received_by.user_profile.full_name
        return None

    def to_representation(self, instance):
        data = super().to_representation(instance)
        today = timezone.localdate()
        # Strictly ensure any appointment whose date has crossed is never represented as active SCHEDULED or CHECKED_IN
        appt_date = instance.appointment_date
        if isinstance(appt_date, str):
            try:
                from datetime import datetime
                appt_date = datetime.strptime(appt_date[:10], '%Y-%m-%d').date()
            except Exception:
                appt_date = None

        if appt_date and appt_date < today and data.get('status') in ['SCHEDULED', 'CHECKED_IN']:
            data['status'] = 'NO_SHOW'
        return data

    def get_lounge_waiting_count(self, obj):
        try:
            today = timezone.localdate()
            # Waiting lounge queue is strictly for TODAY
            if str(obj.appointment_date)[:10] != str(today) or obj.status not in ['SCHEDULED', 'CHECKED_IN', 'IN_CONSULTATION']:
                return 0
            return Appointment.objects.filter(
                doctor=obj.doctor,
                appointment_date=today,
                status__in=['SCHEDULED', 'CHECKED_IN']
            ).count()
        except Exception:
            return 0

    def get_serving_token(self, obj):
        try:
            today = timezone.localdate()
            if str(obj.appointment_date)[:10] != str(today):
                return None
            serving = Appointment.objects.filter(
                doctor=obj.doctor,
                appointment_date=today,
                status='IN_CONSULTATION'
            ).first()
            return serving.token_number if serving else None
        except Exception:
            return None

    def get_tokens_ahead(self, obj):
        import re
        today = timezone.localdate()
        if str(obj.appointment_date)[:10] != str(today) or obj.status not in ['SCHEDULED', 'CHECKED_IN']:
            return 0
        try:
            tok_digits = re.sub(r'\D', '', str(obj.token_number or ''))
            if not tok_digits:
                return 0
            my_tok = int(tok_digits)
            tokens = Appointment.objects.filter(
                doctor=obj.doctor,
                appointment_date=today,
                status__in=['SCHEDULED', 'CHECKED_IN']
            ).exclude(id=obj.id).values_list('token_number', flat=True)
            ahead = 0
            for t in tokens:
                other_digits = re.sub(r'\D', '', str(t or ''))
                if other_digits and int(other_digits) < my_tok:
                    ahead += 1
            return ahead
        except Exception:
            return 0


class EmergencyEncounterSerializer(serializers.ModelSerializer):
    patient_name = serializers.SerializerMethodField()
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    patient_phone = serializers.CharField(source='patient.user_profile.phone_number', read_only=True)
    attending_doctor_name = serializers.CharField(source='attending_doctor.user_profile.full_name', read_only=True)
    triage_nurse_name = serializers.CharField(source='triage_nurse.user_profile.full_name', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    linked_admission_number = serializers.CharField(source='linked_admission.admission_number', read_only=True)

    class Meta:
        model = EmergencyEncounter
        fields = '__all__'

    def get_patient_name(self, obj):
        if obj.patient:
            return obj.patient.user_profile.full_name
        return obj.unregistered_patient_name or 'Unidentified Emergency Patient'


class BedSerializer(serializers.ModelSerializer):
    ward_name = serializers.CharField(source='ward.name', read_only=True)
    ward_type = serializers.CharField(source='ward.ward_type', read_only=True)
    current_patient_name = serializers.SerializerMethodField()

    class Meta:
        model = Bed
        fields = '__all__'

    def get_current_patient_name(self, obj):
        active_adm = obj.admissions.filter(status='ADMITTED').first()
        if active_adm:
            return active_adm.patient.user_profile.full_name
        return None


class WardSerializer(serializers.ModelSerializer):
    beds = BedSerializer(many=True, read_only=True)
    available_beds_count = serializers.SerializerMethodField()
    occupied_beds_count = serializers.SerializerMethodField()
    cleaning_beds_count = serializers.SerializerMethodField()
    maintenance_beds_count = serializers.SerializerMethodField()

    class Meta:
        model = Ward
        fields = '__all__'

    def get_available_beds_count(self, obj):
        return obj.beds.filter(status='AVAILABLE').count()

    def get_occupied_beds_count(self, obj):
        return obj.beds.filter(status='OCCUPIED').count()

    def get_cleaning_beds_count(self, obj):
        return obj.beds.filter(status='CLEANING').count()

    def get_maintenance_beds_count(self, obj):
        return obj.beds.filter(status='MAINTENANCE').count()


class InpatientAdmissionSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    patient_gender = serializers.CharField(source='patient.gender', read_only=True)
    patient_blood_group = serializers.CharField(source='patient.blood_group', read_only=True)
    patient_allergies = serializers.ListField(source='patient.allergies', read_only=True)
    patient_phone = serializers.CharField(source='patient.user_profile.phone_number', read_only=True)
    bed_number = serializers.CharField(source='bed.bed_number', read_only=True)
    ward_name = serializers.CharField(source='bed.ward.name', read_only=True)
    ward_type = serializers.CharField(source='bed.ward.ward_type', read_only=True)
    daily_rate = serializers.DecimalField(source='bed.daily_rate', max_digits=10, decimal_places=2, read_only=True)
    admitting_doctor_name = serializers.CharField(source='admitting_doctor.user_profile.full_name', read_only=True)
    requesting_doctor_name = serializers.CharField(source='requesting_doctor.user_profile.full_name', read_only=True)
    approved_by_name = serializers.CharField(source='approved_by.user_profile.full_name', read_only=True)
    cleared_by_name = serializers.CharField(source='cleared_by.user_profile.full_name', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)
    invoice_status = serializers.CharField(source='invoice.status', read_only=True)
    invoice_total = serializers.DecimalField(source='invoice.total_amount', max_digits=12, decimal_places=2, read_only=True)
    invoice_paid = serializers.DecimalField(source='invoice.paid_amount', max_digits=12, decimal_places=2, read_only=True)
    invoice_balance = serializers.DecimalField(source='invoice.balance_amount', max_digits=12, decimal_places=2, read_only=True)
    running_days = serializers.SerializerMethodField()
    running_bed_charges = serializers.SerializerMethodField()

    class Meta:
        model = InpatientAdmission
        fields = '__all__'

    def get_running_days(self, obj):
        from django.utils import timezone
        start = obj.admission_date
        end = obj.discharge_date or timezone.now()
        diff = (end - start).days
        return max(1, diff if diff > 0 else 1)

    def get_running_bed_charges(self, obj):
        days = self.get_running_days(obj)
        rate = obj.bed.daily_rate if obj.bed else 0
        return str(round(days * rate, 2))


class PatientTransferSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    from_bed_number = serializers.CharField(source='from_bed.bed_number', read_only=True)
    from_ward_name = serializers.CharField(source='from_bed.ward.name', read_only=True)
    to_bed_number = serializers.CharField(source='to_bed.bed_number', read_only=True)
    to_ward_name = serializers.CharField(source='to_bed.ward.name', read_only=True)
    requested_by_name = serializers.CharField(source='requested_by.user_profile.full_name', read_only=True)

    class Meta:
        model = PatientTransfer
        fields = '__all__'


class DailyProgressNoteSerializer(serializers.ModelSerializer):
    recorded_by_name = serializers.CharField(source='recorded_by.user_profile.full_name', read_only=True)

    class Meta:
        model = DailyProgressNote
        fields = '__all__'


class OperatingTheatreSerializer(serializers.ModelSerializer):
    class Meta:
        model = OperatingTheatre
        fields = '__all__'


class SurgicalCaseSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    surgeon_name = serializers.CharField(source='lead_surgeon.user_profile.full_name', read_only=True)
    theatre_name = serializers.CharField(source='theatre.name', read_only=True)

    class Meta:
        model = SurgicalCase
        fields = '__all__'


class ExternalDiagnosticProviderSerializer(serializers.ModelSerializer):
    class Meta:
        model = ExternalDiagnosticProvider
        fields = '__all__'


class LabTestCatalogueSerializer(serializers.ModelSerializer):
    department_name = serializers.CharField(source='department.name', read_only=True)
    provider_name = serializers.CharField(source='external_provider.name', read_only=True)

    class Meta:
        model = LabTestCatalogue
        fields = '__all__'


class LabSampleSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    collected_by_name = serializers.CharField(source='collected_by.user_profile.full_name', read_only=True)
    rejected_by_name = serializers.CharField(source='rejected_by.user_profile.full_name', read_only=True)

    class Meta:
        model = LabSample
        fields = '__all__'


class LabOrderItemSerializer(serializers.ModelSerializer):
    test_name = serializers.CharField(source='test.name', read_only=True)
    test_code = serializers.CharField(source='test.code', read_only=True)
    test_category = serializers.CharField(source='test.category', read_only=True)
    sample_barcode = serializers.CharField(source='sample.sample_barcode', read_only=True)
    entered_by_name = serializers.CharField(source='entered_by.user_profile.full_name', read_only=True)
    validated_by_name = serializers.CharField(source='validated_by.user_profile.full_name', read_only=True)

    class Meta:
        model = LabOrderItem
        fields = '__all__'


def _get_order_payment_summary(obj):
    """
    Computes a unified payment & encounter billing clearance summary for Lab and Radiology orders.
    Distinguishes OPD Paid/Pending, IPD Running Folio, Emergency STAT, and Approved Cashless TPA.
    """
    if getattr(obj, 'encounter_type', None) == 'EMERGENCY' or getattr(obj, 'emergency_encounter_id', None):
        return {
            'status': 'EMERGENCY_STAT',
            'label': 'Emergency STAT',
            'is_cleared': True,
            'invoice_number': obj.invoice.invoice_number if getattr(obj, 'invoice', None) else None,
        }

    if getattr(obj, 'encounter_type', None) == 'IPD' or getattr(obj, 'admission_id', None):
        bed_info = None
        admission = getattr(obj, 'admission', None)
        if admission and getattr(admission, 'bed', None):
            ward_name = admission.bed.ward.name if getattr(admission.bed, 'ward', None) else 'Ward'
            bed_info = f"{ward_name} • Bed {admission.bed.bed_number}"
        return {
            'status': 'IPD_FOLIO',
            'label': 'IPD Running Bill',
            'is_cleared': True,
            'bed_info': bed_info or 'Inpatient Admission',
            'invoice_number': obj.invoice.invoice_number if getattr(obj, 'invoice', None) else None,
        }

    # Check if patient has an approved cashless insurance pre-authorization
    try:
        from apps.billing_finance.models import PreAuthorizationRequest, PreAuthStatus
        has_preauth = PreAuthorizationRequest.objects.filter(
            patient_id=obj.patient_id,
            status__in=[PreAuthStatus.APPROVED, PreAuthStatus.PARTIALLY_APPROVED]
        ).exists()
        if has_preauth:
            return {
                'status': 'INSURANCE_PREAUTH',
                'label': 'Cashless TPA',
                'is_cleared': True,
                'invoice_number': obj.invoice.invoice_number if getattr(obj, 'invoice', None) else None,
            }
    except Exception:
        pass

    invoice = getattr(obj, 'invoice', None)
    if not invoice:
        return {
            'status': 'UNBILLED',
            'label': 'Unbilled',
            'is_cleared': False,
            'invoice_number': None,
        }

    inv_status = getattr(invoice, 'status', 'ISSUED')
    balance = getattr(invoice, 'balance_amount', 0) or 0
    total = getattr(invoice, 'total_amount', 0) or 0

    if inv_status == 'PAID' or float(balance) <= 0:
        return {
            'status': 'PAID',
            'label': 'PAID',
            'is_cleared': True,
            'invoice_number': invoice.invoice_number,
            'total_amount': str(total),
            'balance_amount': '0.00',
        }
    elif inv_status == 'PARTIALLY_PAID':
        return {
            'status': 'PARTIAL',
            'label': f"Partial (Due ₹{balance})",
            'is_cleared': False,
            'invoice_number': invoice.invoice_number,
            'total_amount': str(total),
            'balance_amount': str(balance),
        }
    else:
        return {
            'status': 'PENDING',
            'label': f"Pending (₹{balance})",
            'is_cleared': False,
            'invoice_number': invoice.invoice_number,
            'total_amount': str(total),
            'balance_amount': str(balance),
        }


class LabOrderSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    patient_gender = serializers.CharField(source='patient.gender', read_only=True)
    patient_age = serializers.IntegerField(source='patient.age', read_only=True)
    doctor_name = serializers.CharField(source='doctor.user_profile.full_name', read_only=True)
    doctor_specialty = serializers.CharField(source='doctor.specialization', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    provider_name = serializers.CharField(source='external_provider.name', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)
    invoice_status = serializers.CharField(source='invoice.status', read_only=True)
    payment_summary = serializers.SerializerMethodField()
    items = LabOrderItemSerializer(many=True, read_only=True)
    samples = LabSampleSerializer(many=True, read_only=True)

    class Meta:
        model = LabOrder
        fields = '__all__'

    def get_payment_summary(self, obj):
        return _get_order_payment_summary(obj)


class RadiologyOrderSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    patient_gender = serializers.CharField(source='patient.gender', read_only=True)
    patient_age = serializers.IntegerField(source='patient.age', read_only=True)
    doctor_name = serializers.CharField(source='doctor.user_profile.full_name', read_only=True)
    radiologist_name = serializers.CharField(source='radiologist.user_profile.full_name', read_only=True)
    technician_name = serializers.CharField(source='performing_technician.user_profile.full_name', read_only=True)
    approved_by_name = serializers.CharField(source='approved_by.user_profile.full_name', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    invoice_number = serializers.CharField(source='invoice.invoice_number', read_only=True)
    invoice_status = serializers.CharField(source='invoice.status', read_only=True)
    payment_summary = serializers.SerializerMethodField()

    class Meta:
        model = RadiologyOrder
        fields = '__all__'

    def get_payment_summary(self, obj):
        return _get_order_payment_summary(obj)


class DiagnosticReportSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    prepared_by_name = serializers.CharField(source='prepared_by.user_profile.full_name', read_only=True)
    approved_by_name = serializers.CharField(source='approved_by.user_profile.full_name', read_only=True)
    order_number = serializers.SerializerMethodField()

    class Meta:
        model = DiagnosticReport
        fields = '__all__'

    def get_order_number(self, obj):
        if obj.lab_order:
            return obj.lab_order.order_number
        if obj.radiology_order:
            return obj.radiology_order.order_number
        return ''


class CriticalAlertNotificationSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    doctor_name = serializers.CharField(source='recipient_doctor.user_profile.full_name', read_only=True)
    acknowledged_by_name = serializers.CharField(source='acknowledged_by.user_profile.full_name', read_only=True)
    order_number = serializers.SerializerMethodField()

    class Meta:
        model = CriticalAlertNotification
        fields = '__all__'

    def get_order_number(self, obj):
        if obj.lab_order:
            return obj.lab_order.order_number
        if obj.radiology_order:
            return obj.radiology_order.order_number
        return ''


class DiagnosticEquipmentSerializer(serializers.ModelSerializer):
    branch_name = serializers.CharField(source='branch.name', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True)

    class Meta:
        model = DiagnosticEquipment
        fields = '__all__'


class EquipmentTransmissionLogSerializer(serializers.ModelSerializer):
    equipment_name = serializers.CharField(source='equipment.name', read_only=True)

    class Meta:
        model = EquipmentTransmissionLog
        fields = '__all__'


class HL7TransmissionLogSerializer(serializers.ModelSerializer):
    class Meta:
        model = HL7TransmissionLog
        fields = '__all__'


class DutyRosterSerializer(serializers.ModelSerializer):
    staff_name = serializers.CharField(source='staff.user_profile.full_name', read_only=True)
    designation = serializers.CharField(source='staff.designation', read_only=True)
    department_name = serializers.CharField(source='department.name', read_only=True)

    class Meta:
        model = DutyRoster
        fields = '__all__'


class ConsultationAddendumSerializer(serializers.ModelSerializer):
    doctor_name = serializers.CharField(source='doctor.user_profile.full_name', read_only=True)

    class Meta:
        model = ConsultationAddendum
        fields = '__all__'


class ClinicalReferralSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    referring_doctor_name = serializers.CharField(source='referring_doctor.user_profile.full_name', read_only=True)
    receiving_doctor_name = serializers.CharField(source='receiving_doctor.user_profile.full_name', read_only=True)
    receiving_department_name = serializers.CharField(source='receiving_department.name', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)

    class Meta:
        model = ClinicalReferral
        fields = '__all__'


class MedicalDocumentSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    patient_age = serializers.IntegerField(source='patient.age', read_only=True)
    patient_gender = serializers.CharField(source='patient.gender', read_only=True)
    doctor_name = serializers.CharField(source='doctor.user_profile.full_name', read_only=True)
    doctor_qualification = serializers.CharField(source='doctor.qualification', read_only=True)
    doctor_registration_number = serializers.CharField(source='doctor.medical_license_number', read_only=True)
    doctor_specialization = serializers.CharField(source='doctor.specialization', read_only=True)
    branch_name = serializers.CharField(source='branch.name', read_only=True)

    class Meta:
        model = MedicalDocument
        fields = '__all__'


class DoctorNotificationSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)

    class Meta:
        model = DoctorNotification
        fields = '__all__'

