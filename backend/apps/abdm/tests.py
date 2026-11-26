import json
import uuid
from datetime import date, timedelta
from django.test import TestCase
from django.utils import timezone
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.core.models import Hospital, Branch, Department, HospitalStatus
from apps.authentication.models import (
    Role, RoleEnum, UserProfile, StaffProfile, PatientProfile,
    HospitalMembership, MembershipStatus, StaffStatus, GenderEnum,
)
from apps.clinical.models import Appointment, AppointmentStatus, AppointmentType
from apps.abdm.models import (
    ABDMIntegrationConfig, PatientABHAMapping, ABDMConsentRecord,
    ABDMHealthRecordExchange, ABDMAuditLog, ABHAVerificationStatus,
)

User = get_user_model()


class ABDMIntegrationTestCase(TestCase):
    """
    Automated verification suite for ABHA, ABDM v3, NRCeS FHIR R4, Consent-Gated HIE-CM,
    encryption, audit scrubbing, and multi-tenant isolation.
    """

    def setUp(self):
        self.client = APIClient()
        self.roles = {}
        for r_val, r_label in RoleEnum.choices:
            self.roles[r_val], _ = Role.objects.get_or_create(name=r_val, defaults={'display_name': r_label})

        self.hosp_a = Hospital.objects.create(
            name='ABDM Hospital A', code='ABDM-A', registration_number='ABDM-REG-A',
            address_line1='1 Health Ave', city='Pune', state='Maharashtra', postal_code='411001',
            status=HospitalStatus.ACTIVE,
        )
        self.hosp_b = Hospital.objects.create(
            name='ABDM Hospital B', code='ABDM-B', registration_number='ABDM-REG-B',
            address_line1='2 Health Ave', city='Delhi', state='Delhi', postal_code='110001',
            status=HospitalStatus.ACTIVE,
        )
        self.branch_a = Branch.objects.create(
            hospital=self.hosp_a, name='A Main', code='ABDM-A-M', is_main_branch=True,
            address_line1='1 Health Ave', city='Pune', state='Maharashtra', postal_code='411001',
        )
        self.branch_b = Branch.objects.create(
            hospital=self.hosp_b, name='B Main', code='ABDM-B-M', is_main_branch=True,
            address_line1='2 Health Ave', city='Delhi', state='Delhi', postal_code='110001',
        )
        self.dept_a = Department.objects.create(hospital=self.hosp_a, branch=self.branch_a, name='General Medicine', code='GM')

        self.admin_a_user, self.admin_a_prof, self.admin_a_staff = self._mk_staff(
            'admin@abdma.org', 'Aarav', 'Admin', RoleEnum.HOSPITAL_ADMIN, self.hosp_a, self.branch_a, 'EMP-ABDM-A1'
        )
        self.admin_b_user, self.admin_b_prof, _ = self._mk_staff(
            'admin@abdmb.org', 'Bina', 'Admin', RoleEnum.HOSPITAL_ADMIN, self.hosp_b, self.branch_b, 'EMP-ABDM-B1'
        )
        self.pat_a = self._mk_patient('pat1@abdma.org', 'Riya', 'Sharma', self.hosp_a, self.branch_a, 'MRN-ABDM-001')
        self.pat_a2 = self._mk_patient('pat2@abdma.org', 'Rohan', 'Verma', self.hosp_a, self.branch_a, 'MRN-ABDM-002')
        self.pat_b = self._mk_patient('pat1@abdmb.org', 'Riya', 'Sharma', self.hosp_b, self.branch_b, 'MRN-ABDM-B01')

        # Real clinical appointment for FHIR OPConsultRecord test
        self.appt_a = Appointment.objects.create(
            hospital=self.hosp_a,
            branch=self.branch_a,
            department=self.dept_a,
            patient=self.pat_a,
            doctor=self.admin_a_staff,
            appointment_number='APT-ABDM-001',
            appointment_type=AppointmentType.SCHEDULED,
            appointment_date=date.today(),
            time_slot='10:00 - 10:15',
            status=AppointmentStatus.COMPLETED,
            chief_complaint='Persistent dry cough for 4 days',
            diagnosis='Acute viral bronchitis',
            vitals={'bp': '120/80', 'temp': '98.6 F'},
        )

    def _mk_staff(self, email, first, last, role_name, hosp, branch, emp_id):
        sub = uuid.uuid4()
        u = User.objects.create_user(username=str(sub), email=email, password='Password@123')
        prof = UserProfile.objects.create(
            supabase_user_id=sub, email=email, first_name=first, last_name=last,
            role=self.roles[role_name], is_verified=True,
        )
        staff = StaffProfile.objects.create(
            user_profile=prof, hospital=hosp, branch=branch, employee_id=emp_id,
            designation=role_name, status=StaffStatus.ACTIVE,
        )
        HospitalMembership.objects.create(
            hospital=hosp, user_profile=prof, role=self.roles[role_name],
            branch=branch, employee_id=emp_id, membership_status=MembershipStatus.ACTIVE, is_primary=True,
        )
        return u, prof, staff

    def _mk_patient(self, email, first, last, hosp, branch, mrn):
        sub = uuid.uuid4()
        User.objects.create_user(username=str(sub), email=email, password='Password@123')
        prof = UserProfile.objects.create(
            supabase_user_id=sub, email=email, first_name=first, last_name=last,
            role=self.roles[RoleEnum.PATIENT], is_verified=True,
        )
        pat = PatientProfile.objects.create(
            user_profile=prof, hospital=hosp, primary_branch=branch,
            medical_record_number=mrn, gender=GenderEnum.FEMALE, allergies=['Penicillin'],
        )
        return pat

    def test_01_abha_link_encryption_authorization_and_duplicate_prevention(self):
        self.client.force_authenticate(user=self.admin_a_user)

        # Without patient_authorized -> 400
        res_unauth = self.client.post('/api/v1/abdm/abha/link/', {
            'patient_id': str(self.pat_a.id),
            'abha_number': '12-3456-7890-1234',
            'abha_address': 'riya.sharma@sbx',
            'patient_authorized': False,
        }, format='json')
        self.assertEqual(res_unauth.status_code, 400)

        # With explicit patient authorization -> 201, masked & encrypted, NOT falsely VERIFIED
        res_ok = self.client.post('/api/v1/abdm/abha/link/', {
            'patient_id': str(self.pat_a.id),
            'abha_number': '12-3456-7890-1234',
            'abha_address': 'riya.sharma@sbx',
            'patient_authorized': True,
        }, format='json')
        self.assertEqual(res_ok.status_code, 201)
        self.assertEqual(res_ok.data['abha_number_masked'], 'XX-XXXX-XXXX-1234')
        self.assertEqual(res_ok.data['verification_status'], ABHAVerificationStatus.UNVERIFIED)

        # Raw ABHA number is encrypted at rest
        mapping = PatientABHAMapping.objects.get(patient=self.pat_a)
        self.assertNotIn('12-3456-7890-1234', mapping.abha_number_encrypted)
        self.assertEqual(mapping.get_abha_number(), '12-3456-7890-1234')

        # Duplicate ABHA in same hospital -> 409 Conflict
        res_dup = self.client.post('/api/v1/abdm/abha/link/', {
            'patient_id': str(self.pat_a2.id),
            'abha_number': '12-3456-7890-1234',
            'patient_authorized': True,
        }, format='json')
        self.assertEqual(res_dup.status_code, 409)

        # Same ABHA CAN be linked to patient's record in Hospital B!
        self.client.force_authenticate(user=self.admin_b_user)
        res_b = self.client.post('/api/v1/abdm/abha/link/', {
            'patient_id': str(self.pat_b.id),
            'abha_number': '12-3456-7890-1234',
            'patient_authorized': True,
        }, format='json')
        self.assertEqual(res_b.status_code, 201)

    def test_02_abha_qr_scan_validation(self):
        self.client.force_authenticate(user=self.admin_a_user)

        # Malformed QR -> 400
        res_bad = self.client.post('/api/v1/abdm/abha/scan-qr/', {'qr_payload': 'not-json'}, format='json')
        self.assertEqual(res_bad.status_code, 400)

        # Valid official ABHA QR JSON -> 200 with abdm_verified=False
        qr = json.dumps({'hidn': '98-7654-3210-9876', 'hid': 'rohan@sbx', 'name': 'Rohan Verma', 'mobile': '9876543210'})
        res_ok = self.client.post('/api/v1/abdm/abha/scan-qr/', {'qr_payload': qr}, format='json')
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.data['parsed_qr']['abha_number_masked'], 'XX-XXXX-XXXX-9876')
        self.assertFalse(res_ok.data['parsed_qr']['abdm_verified'])

    def test_03_abdm_config_encryption_and_honest_unconfigured_otp(self):
        self.client.force_authenticate(user=self.admin_a_user)

        # Calling OTP before credentials configured -> 400 ABDM_NOT_CONFIGURED (never fakes success)
        res_otp = self.client.post('/api/v1/abdm/abha/register-otp/', {
            'patient_id': str(self.pat_a.id),
            'encrypted_login_id': 'rsa-encrypted-blob',
        }, format='json')
        self.assertEqual(res_otp.status_code, 400)
        self.assertEqual(res_otp.data['code'], 'ABDM_NOT_CONFIGURED')

        # Save encrypted config -> never leaks plaintext secret in response
        res_cfg = self.client.patch('/api/v1/abdm/config/', {
            'environment': 'SANDBOX',
            'client_identifier': 'SBX_CLIENT_001',
            'client_secret': 'SUPER_SECRET_ABDM_KEY',
            'hip_id': 'HFR-PUNE-001',
        }, format='json')
        self.assertEqual(res_cfg.status_code, 200)
        self.assertTrue(res_cfg.data['has_credentials'])
        self.assertNotIn('SUPER_SECRET_ABDM_KEY', json.dumps(res_cfg.data, default=str))

    def test_04_nrces_fhir_r4_bundle_generation_and_validation(self):
        self.client.force_authenticate(user=self.admin_a_user)
        res = self.client.get(f'/api/v1/abdm/fhir/bundle/?patient_id={self.pat_a.id}&record_type=OPConsultRecord')
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.data['valid'])
        bundle = res.data['bundle']
        self.assertEqual(bundle['resourceType'], 'Bundle')
        self.assertEqual(bundle['type'], 'document')
        resource_types = [e['resource']['resourceType'] for e in bundle['entry']]
        self.assertEqual(resource_types[0], 'Composition')
        self.assertIn('Patient', resource_types)
        self.assertIn('Organization', resource_types)
        self.assertIn('Encounter', resource_types)
        self.assertIn('Condition', resource_types)
        self.assertIn('AllergyIntolerance', resource_types)

    def test_05_consent_gated_hie_exchange_and_callbacks(self):
        self.client.force_authenticate(user=self.admin_a_user)

        # 1. Create Consent Request (status=REQUESTED)
        res_c = self.client.post('/api/v1/abdm/consents/', {
            'patient_id': str(self.pat_a.id),
            'purpose': 'CAREMGT',
            'requested_by': 'Dr. Specialist',
        }, format='json')
        self.assertEqual(res_c.status_code, 201)
        consent_id = res_c.data['id']
        consent_req_id = res_c.data['consent_request_id']

        # 2. Attempt HIE transfer BEFORE consent is GRANTED -> 403 Forbidden
        res_blk = self.client.post('/api/v1/abdm/exchanges/', {
            'consent_id': consent_id,
            'record_type': 'OPConsultRecord',
        }, format='json')
        self.assertEqual(res_blk.status_code, 403)

        # 3. Official ABDM HIU Callback notifies GRANTED with artefact ID
        artefact_id = str(uuid.uuid4())
        res_cb = self.client.post('/api/v1/abdm/callbacks/v3/hiu/consent/request/notify', {
            'notification': {
                'consentRequestId': consent_req_id,
                'status': 'GRANTED',
                'consentArtefacts': [{'id': artefact_id}],
            }
        }, format='json')
        self.assertEqual(res_cb.status_code, 202)

        # 4. Now HIE exchange succeeds -> 201 Created
        res_ex = self.client.post('/api/v1/abdm/exchanges/', {
            'consent_id': consent_id,
            'record_type': 'OPConsultRecord',
        }, format='json')
        self.assertEqual(res_ex.status_code, 201)
        self.assertTrue(bool(res_ex.data['fhir_bundle_id']))

        # 5. Revoke consent -> subsequent transfer blocked with 403
        self.client.post(f'/api/v1/abdm/consents/{consent_id}/action/', {'action': 'REVOKE'}, format='json')
        res_rev = self.client.post('/api/v1/abdm/exchanges/', {
            'consent_id': consent_id,
            'record_type': 'OPConsultRecord',
        }, format='json')
        self.assertEqual(res_rev.status_code, 403)

    def test_06_audit_log_secret_scrubbing_and_tenant_isolation(self):
        # Verify audit log redacts forbidden secrets
        log = ABDMAuditLog.objects.create(
            hospital=self.hosp_a,
            patient=self.pat_a,
            operation='TEST_SCRUB',
            details={'otp': '123456', 'aadhaar_number': '123412341234', 'accessToken': 'eyJ...', 'safe_key': 'ok'},
        )
        self.assertEqual(log.details['otp'], '[REDACTED]')
        self.assertEqual(log.details['aadhaar_number'], '[REDACTED]')
        self.assertEqual(log.details['accessToken'], '[REDACTED]')
        self.assertEqual(log.details['safe_key'], 'ok')

        # Cross-tenant isolation: Hospital B cannot generate FHIR bundle for Hospital A's patient
        self.client.force_authenticate(user=self.admin_b_user)
        res_cross = self.client.get(f'/api/v1/abdm/fhir/bundle/?patient_id={self.pat_a.id}&record_type=OPConsultRecord')
        self.assertEqual(res_cross.status_code, 404)

    def test_07_pmjay_cashless_claims_and_tenant_isolation(self):
        self.client.force_authenticate(user=self.admin_a_user)

        # 1. Fetch official HBP 2.2 package catalog
        res_pkgs = self.client.get('/api/v1/abdm/pmjay/packages/')
        self.assertEqual(res_pkgs.status_code, 200)
        self.assertGreaterEqual(len(res_pkgs.data), 5)

        # 2. Submit PM-JAY cashless pre-authorization
        res_create = self.client.post('/api/v1/abdm/pmjay/claims/', {
            'patient_id': str(self.pat_a.id),
            'pmjay_id': 'PMJAY-99887766',
            'family_id': 'SECC-FAM-101',
            'package_code': 'SG001A',
            'clinical_notes': 'Acute appendicitis — laparoscopic appendectomy',
        }, format='json')
        self.assertEqual(res_create.status_code, 201)
        claim_id = res_create.data['id']
        self.assertEqual(res_create.data['patient_payable'], 0.0)
        self.assertEqual(res_create.data['claim_status'], 'PREAUTH_SUBMITTED')

        # 3. Advance Pre-Auth Approved -> Settled
        res_app = self.client.patch(f'/api/v1/abdm/pmjay/claims/{claim_id}/', {'claim_status': 'PREAUTH_APPROVED'}, format='json')
        self.assertEqual(res_app.status_code, 200)
        self.assertEqual(res_app.data['approved_amount'], 18000.0)

        res_settle = self.client.patch(f'/api/v1/abdm/pmjay/claims/{claim_id}/', {'claim_status': 'SETTLED'}, format='json')
        self.assertEqual(res_settle.status_code, 200)
        self.assertEqual(res_settle.data['settled_amount'], 18000.0)

        # 4. Cross-tenant isolation: Hospital B cannot view or update Hospital A's PM-JAY claim
        self.client.force_authenticate(user=self.admin_b_user)
        res_b_list = self.client.get('/api/v1/abdm/pmjay/claims/')
        self.assertEqual(res_b_list.status_code, 200)
        self.assertEqual(len(res_b_list.data['results']), 0)
        res_b_patch = self.client.patch(f'/api/v1/abdm/pmjay/claims/{claim_id}/', {'claim_status': 'REJECTED'}, format='json')
        self.assertEqual(res_b_patch.status_code, 404)

    def test_08_dhis2_aggregate_public_health_reporting(self):
        self.client.force_authenticate(user=self.admin_a_user)

        res_agg = self.client.get('/api/v1/abdm/dhis2/aggregate/')
        self.assertEqual(res_agg.status_code, 200)
        self.assertEqual(res_agg.data['hospital_code'], self.hosp_a.code)
        self.assertIn('dataValues', res_agg.data['dhis2_payload'])
        self.assertGreaterEqual(len(res_agg.data['indicators']), 8)

        # Record a DHIS2 JSON export submission
        res_sub = self.client.post('/api/v1/abdm/dhis2/submissions/', {
            'period': res_agg.data['period'],
            'org_unit_id': res_agg.data['org_unit_id'],
            'submission_mode': 'EXPORT_JSON',
            'payload_json': res_agg.data['dhis2_payload'],
        }, format='json')
        self.assertEqual(res_sub.status_code, 201)
        self.assertEqual(res_sub.data['status'], 'GENERATED')
