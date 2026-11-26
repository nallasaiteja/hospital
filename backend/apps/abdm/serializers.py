from rest_framework import serializers
from apps.abdm.models import (
    ABDMIntegrationConfig,
    PatientABHAMapping,
    ABDMConsentRecord,
    ABDMHealthRecordExchange,
    ABDMAuditLog,
)


class ABDMIntegrationConfigSerializer(serializers.ModelSerializer):
    has_credentials = serializers.BooleanField(read_only=True)
    hospital_name = serializers.CharField(source='hospital.name', read_only=True)

    class Meta:
        model = ABDMIntegrationConfig
        fields = [
            'id', 'hospital', 'hospital_name', 'environment', 'integration_status',
            'client_identifier', 'has_credentials', 'hip_id', 'hiu_id',
            'bridge_id', 'callback_base_url', 'last_successful_sync',
            'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'hospital', 'has_credentials', 'last_successful_sync', 'created_at', 'updated_at']


class PatientABHAMappingSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    patient_phone = serializers.CharField(source='patient.user_profile.phone_number', read_only=True)

    class Meta:
        model = PatientABHAMapping
        fields = [
            'id', 'hospital', 'patient', 'patient_name', 'patient_mrn', 'patient_phone',
            'abha_number_masked', 'abha_address', 'verification_status',
            'verification_method', 'patient_authorized', 'verified_at',
            'linked_at', 'created_at', 'updated_at',
        ]
        read_only_fields = ['id', 'hospital', 'abha_number_masked', 'verified_at', 'linked_at', 'created_at', 'updated_at']


class ABDMConsentRecordSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    is_valid_for_exchange = serializers.BooleanField(read_only=True)

    class Meta:
        model = ABDMConsentRecord
        fields = [
            'id', 'hospital', 'patient', 'patient_name', 'patient_mrn',
            'consent_request_id', 'consent_artefact_id', 'direction',
            'consent_status', 'purpose', 'hi_types', 'data_from', 'data_to',
            'requested_by', 'requesting_facility_name', 'is_valid_for_exchange',
            'granted_at', 'expiry_at', 'revoked_at', 'created_at',
        ]
        read_only_fields = ['id', 'hospital', 'consent_request_id', 'is_valid_for_exchange', 'created_at']


class ABDMHealthRecordExchangeSerializer(serializers.ModelSerializer):
    patient_name = serializers.CharField(source='patient.user_profile.full_name', read_only=True)
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True)
    consent_request_id = serializers.CharField(source='consent.consent_request_id', read_only=True)

    class Meta:
        model = ABDMHealthRecordExchange
        fields = [
            'id', 'hospital', 'patient', 'patient_name', 'patient_mrn',
            'consent', 'consent_request_id', 'transaction_reference',
            'request_type', 'record_type', 'exchange_status',
            'fhir_bundle_id', 'source_encounter_id', 'error_message',
            'created_at', 'completed_at',
        ]


class ABDMAuditLogSerializer(serializers.ModelSerializer):
    patient_mrn = serializers.CharField(source='patient.medical_record_number', read_only=True, default=None)

    class Meta:
        model = ABDMAuditLog
        fields = [
            'id', 'hospital', 'patient', 'patient_mrn', 'actor_email',
            'operation', 'transaction_reference', 'consent_reference',
            'outcome', 'details', 'created_at',
        ]
