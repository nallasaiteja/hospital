import uuid
from datetime import timedelta
from decimal import Decimal
from django.test import TestCase
from django.utils import timezone
from django.contrib.auth import get_user_model
from rest_framework.test import APIClient

from apps.core.models import Hospital, Branch, Department, HospitalStatus
from apps.core.tenant_context import tenant_context, get_current_hospital_id
from apps.authentication.models import (
    Role, RoleEnum, UserProfile, StaffProfile, PatientProfile,
    HospitalMembership, MembershipStatus, StaffStatus, GenderEnum,
)
from apps.billing_finance.models import Invoice, InvoiceStatus
from apps.saas_platform.models import (
    SubscriptionPlan, HospitalSubscription, SubscriptionStatus,
    HospitalRegistrationRequest, PlatformAuditLog,
)

User = get_user_model()


class MultiTenantSaaSSecurityTestCase(TestCase):
    """
    Comprehensive 3-Hospital Multi-Tenant SaaS Security & Isolation Test Suite.
    Tests Hospital A, Hospital B, Hospital C, a multi-hospital doctor (Dr. Ravi),
    and the Platform Super Admin via direct API calls.
    """

    def setUp(self):
        self.client = APIClient()

        # Roles
        self.roles = {}
        for r_val, r_label in RoleEnum.choices:
            self.roles[r_val], _ = Role.objects.get_or_create(
                name=r_val, defaults={'display_name': r_label}
            )

        # Plans
        self.plan_basic = SubscriptionPlan.objects.create(
            code='BASIC', tier='BASIC', name='Basic Plan',
            price_amount=Decimal('2999.00'), max_branches=1, max_users=20, max_beds=25,
            enabled_modules=['DASHBOARD', 'PATIENTS', 'OPD', 'BILLING'],
        )
        self.plan_enterprise = SubscriptionPlan.objects.create(
            code='ENTERPRISE', tier='ENTERPRISE', name='Enterprise Plan',
            price_amount=Decimal('19999.00'), max_branches=10, max_users=500, max_beds=1000,
            enabled_modules=['*'],
        )

        # Three independent demo hospitals
        self.hosp_a = self._create_hospital('Hospital Alpha', 'HOSP-A', 'REG-A-001', self.plan_enterprise)
        self.hosp_b = self._create_hospital('Hospital Beta', 'HOSP-B', 'REG-B-002', self.plan_enterprise)
        self.hosp_c = self._create_hospital('Hospital Gamma', 'HOSP-C', 'REG-C-003', self.plan_basic)

        self.branch_a = self._create_branch(self.hosp_a, 'Alpha Main', 'A-MAIN')
        self.branch_b = self._create_branch(self.hosp_b, 'Beta Main', 'B-MAIN')
        self.branch_c = self._create_branch(self.hosp_c, 'Gamma Main', 'C-MAIN')

        self.dept_a = Department.objects.create(hospital=self.hosp_a, branch=self.branch_a, name='Cardiology', code='CARD')
        self.dept_b = Department.objects.create(hospital=self.hosp_b, branch=self.branch_b, name='Orthopedics', code='ORTHO')

        # Platform Super Admin
        self.platform_admin_user, self.platform_admin_prof = self._create_user(
            'platform.admin@saas.io', 'Platform', 'Owner', RoleEnum.PLATFORM_SUPER_ADMIN
        )

        # Hospital A users
        self.admin_a_user, self.admin_a_prof = self._create_staff(
            'admin@hospa.com', 'Alice', 'AdminA', RoleEnum.SUPER_ADMIN, self.hosp_a, self.branch_a, 'EMP-A-ADM'
        )
        self.doc_a_user, self.doc_a_prof = self._create_staff(
            'doc@hospa.com', 'Arjun', 'DoctorA', RoleEnum.DOCTOR, self.hosp_a, self.branch_a, 'EMP-A-DOC', self.dept_a
        )
        self.fin_a_user, self.fin_a_prof = self._create_staff(
            'fin@hospa.com', 'Asha', 'FinanceA', RoleEnum.FINANCE_MANAGER, self.hosp_a, self.branch_a, 'EMP-A-FIN'
        )
        self.pat_a_user, self.pat_a_prof, self.patient_a = self._create_patient(
            'pat@hospa.com', 'Aarav', 'PatientA', self.hosp_a, self.branch_a, 'MRN-A-001'
        )

        # Hospital B users
        self.admin_b_user, self.admin_b_prof = self._create_staff(
            'admin@hospb.com', 'Bharat', 'AdminB', RoleEnum.SUPER_ADMIN, self.hosp_b, self.branch_b, 'EMP-B-ADM'
        )
        self.pat_b_user, self.pat_b_prof, self.patient_b = self._create_patient(
            'pat@hospb.com', 'Bhavna', 'PatientB', self.hosp_b, self.branch_b, 'MRN-B-001'
        )

        # Hospital C user (Basic plan)
        self.admin_c_user, self.admin_c_prof = self._create_staff(
            'admin@hospc.com', 'Chetan', 'AdminC', RoleEnum.HOSPITAL_ADMIN, self.hosp_c, self.branch_c, 'EMP-C-ADM'
        )

        # Multi-Hospital Doctor: Dr. Ravi (DOCTOR in Hospital A, DEPARTMENT_HEAD in Hospital B)
        self.ravi_user, self.ravi_prof = self._create_staff(
            'dr.ravi@multi.com', 'Ravi', 'Verma', RoleEnum.DOCTOR, self.hosp_a, self.branch_a, 'EMP-RAVI-A', self.dept_a
        )
        HospitalMembership.objects.create(
            hospital=self.hosp_b,
            user_profile=self.ravi_prof,
            role=self.roles[RoleEnum.DEPARTMENT_HEAD],
            branch=self.branch_b,
            department=self.dept_b,
            employee_id='EMP-RAVI-B',
            membership_status=MembershipStatus.ACTIVE,
            is_primary=False,
        )

        # Invoices in Hospital A and Hospital B
        self.inv_a = Invoice.objects.create(
            hospital=self.hosp_a, branch=self.branch_a, patient=self.patient_a,
            invoice_number='INV-A-1001', encounter_type='OPD',
            total_amount=Decimal('1200.00'), paid_amount=Decimal('1200.00'),
            balance_amount=Decimal('0.00'), status=InvoiceStatus.PAID,
        )
        self.inv_b = Invoice.objects.create(
            hospital=self.hosp_b, branch=self.branch_b, patient=self.patient_b,
            invoice_number='INV-B-2001', encounter_type='OPD',
            total_amount=Decimal('3500.00'), paid_amount=Decimal('3500.00'),
            balance_amount=Decimal('0.00'), status=InvoiceStatus.PAID,
        )

    def _create_hospital(self, name, code, reg_no, plan):
        h = Hospital.objects.create(
            name=name, code=code, registration_number=reg_no,
            address_line1='100 Health Rd', city='Hyderabad', state='Telangana', postal_code='500001',
            status=HospitalStatus.ACTIVE, subscription_plan=plan,
        )
        today = timezone.localdate()
        HospitalSubscription.objects.create(
            hospital=h, plan=plan, status=SubscriptionStatus.ACTIVE,
            billing_cycle=plan.billing_cycle, start_date=today, expiry_date=today + timedelta(days=90),
        )
        return h

    def _create_branch(self, hospital, name, code):
        return Branch.objects.create(
            hospital=hospital, name=name, code=code, is_main_branch=True,
            address_line1='100 Health Rd', city='Hyderabad', state='Telangana', postal_code='500001',
        )

    def _create_user(self, email, first, last, role_name):
        sub_id = uuid.uuid4()
        u = User.objects.create_user(username=str(sub_id), email=email, password='Password@123')
        prof = UserProfile.objects.create(
            supabase_user_id=sub_id, email=email, first_name=first, last_name=last,
            role=self.roles[role_name], is_verified=True,
        )
        return u, prof

    def _create_staff(self, email, first, last, role_name, hospital, branch, emp_id, dept=None):
        u, prof = self._create_user(email, first, last, role_name)
        StaffProfile.objects.create(
            user_profile=prof, hospital=hospital, branch=branch, department=dept,
            employee_id=emp_id, designation=role_name, status=StaffStatus.ACTIVE,
        )
        HospitalMembership.objects.create(
            hospital=hospital, user_profile=prof, role=self.roles[role_name],
            branch=branch, department=dept, employee_id=emp_id,
            membership_status=MembershipStatus.ACTIVE, is_primary=True,
        )
        return u, prof

    def _create_patient(self, email, first, last, hospital, branch, mrn):
        u, prof = self._create_user(email, first, last, RoleEnum.PATIENT)
        pat = PatientProfile.objects.create(
            user_profile=prof, hospital=hospital, primary_branch=branch,
            medical_record_number=mrn, gender=GenderEnum.MALE,
        )
        HospitalMembership.objects.create(
            hospital=hospital, user_profile=prof, role=self.roles[RoleEnum.PATIENT],
            branch=branch, membership_status=MembershipStatus.ACTIVE, is_primary=True,
        )
        return u, prof, pat

    # ------------------------------------------------------------------
    # SECURITY & ISOLATION TEST SCENARIOS
    # ------------------------------------------------------------------

    def test_01_hospital_a_doctor_sees_only_hospital_a_patients(self):
        self.client.force_authenticate(user=self.doc_a_user)
        res = self.client.get('/api/v1/core/patients/')
        self.assertEqual(res.status_code, 200)
        items = res.data.get('results', res.data) if isinstance(res.data, dict) else res.data
        mrns = [p['medical_record_number'] for p in items]
        self.assertIn('MRN-A-001', mrns)
        self.assertNotIn('MRN-B-001', mrns)

    def test_02_hospital_a_doctor_blocked_from_hospital_b_header_or_branch(self):
        self.client.force_authenticate(user=self.doc_a_user)
        # Forged X-Hospital-ID header -> 403
        res_hdr = self.client.get('/api/v1/core/patients/', HTTP_X_HOSPITAL_ID=str(self.hosp_b.id))
        self.assertEqual(res_hdr.status_code, 403)
        # Cross-tenant branch_id query param -> 403
        res_br = self.client.get(f'/api/v1/core/patients/?branch_id={self.branch_b.id}')
        self.assertEqual(res_br.status_code, 403)

    def test_03_hospital_b_admin_cannot_modify_hospital_a_users(self):
        self.client.force_authenticate(user=self.admin_b_user)
        res = self.client.patch(
            f'/api/v1/auth/users/{self.doc_a_prof.id}/',
            {'is_active': False},
            format='json',
        )
        self.assertEqual(res.status_code, 403)
        self.doc_a_prof.refresh_from_db()
        self.assertTrue(self.doc_a_prof.is_active)

    def test_04_hospital_a_finance_cannot_view_hospital_b_invoices(self):
        self.client.force_authenticate(user=self.fin_a_user)
        res = self.client.get('/api/v1/billing-finance/invoices/')
        self.assertEqual(res.status_code, 200)
        items = res.data if isinstance(res.data, list) else res.data.get('results', [])
        inv_nums = [i['invoice_number'] for i in items]
        self.assertIn('INV-A-1001', inv_nums)
        self.assertNotIn('INV-B-2001', inv_nums)

        # Direct branch_id tampering -> 403
        res_b = self.client.get(f'/api/v1/billing-finance/invoices/?branch_id={self.branch_b.id}')
        self.assertEqual(res_b.status_code, 403)

    def test_05_multi_hospital_doctor_switching_and_independent_roles(self):
        self.client.force_authenticate(user=self.ravi_user)

        # Initial /auth/me without header -> requires_hospital_selection = True
        res_me = self.client.get('/api/v1/auth/me/')
        self.assertEqual(res_me.status_code, 200)
        self.assertTrue(res_me.data['requires_hospital_selection'])
        self.assertEqual(len(res_me.data['memberships']), 2)
        self.assertEqual(res_me.data['role'], RoleEnum.DOCTOR)

        # Switch to Hospital B -> role becomes DEPARTMENT_HEAD
        res_sw = self.client.post('/api/v1/auth/switch-hospital/', {'hospital_id': str(self.hosp_b.id)}, format='json')
        self.assertEqual(res_sw.status_code, 200)
        self.assertEqual(res_sw.data['role'], RoleEnum.DEPARTMENT_HEAD)

        # Calling /auth/me with X-Hospital-ID = Hospital B reflects DEPARTMENT_HEAD
        res_me_b = self.client.get('/api/v1/auth/me/', HTTP_X_HOSPITAL_ID=str(self.hosp_b.id))
        self.assertEqual(res_me_b.status_code, 200)
        self.assertEqual(res_me_b.data['role'], RoleEnum.DEPARTMENT_HEAD)
        self.assertFalse(res_me_b.data['requires_hospital_selection'])

        # Attempt to switch to unauthorized Hospital C -> 403
        res_sw_c = self.client.post('/api/v1/auth/switch-hospital/', {'hospital_id': str(self.hosp_c.id)}, format='json')
        self.assertEqual(res_sw_c.status_code, 403)

    def test_06_platform_super_admin_dashboard_and_clinical_isolation(self):
        self.client.force_authenticate(user=self.platform_admin_user)

        # Platform dashboard works
        res_dash = self.client.get('/api/v1/platform/dashboard/')
        self.assertEqual(res_dash.status_code, 200)
        self.assertEqual(res_dash.data['kpis']['total_hospitals'], 3)

        # Platform Super Admin CANNOT access clinical/patient records directly
        res_pat = self.client.get('/api/v1/core/patients/')
        self.assertEqual(res_pat.status_code, 403)

    def test_07_hospital_registration_deduplication_and_approval_provisioning(self):
        payload = {
            'hospital_name': 'Delta Care Hospital',
            'registration_number': 'REG-D-999',
            'hospital_type': 'MULTI_SPECIALTY',
            'contact_person': 'Dr. Deepak Rao',
            'email': 'admin@deltacare.org',
            'phone': '+91 9876543210',
            'address': '42 Ring Road',
            'city': 'Bengaluru',
            'state': 'Karnataka',
            'number_of_beds': 120,
            'number_of_branches': 2,
            'required_modules': ['OPD', 'IPD', 'BILLING'],
            'requested_plan': str(self.plan_basic.id),
        }
        # Public submission
        res1 = self.client.post('/api/v1/platform/register-hospital/', payload, format='json')
        self.assertEqual(res1.status_code, 201)
        reg_id = res1.data['registration']['id']

        # Duplicate registration rejected
        res_dup = self.client.post('/api/v1/platform/register-hospital/', payload, format='json')
        self.assertEqual(res_dup.status_code, 400)

        # Platform Super Admin approves -> provisions Hospital + Branch + Admin + Membership
        self.client.force_authenticate(user=self.platform_admin_user)
        res_app = self.client.post(f'/api/v1/platform/registrations/{reg_id}/review/', {'decision': 'APPROVE'}, format='json')
        self.assertEqual(res_app.status_code, 201)
        self.assertEqual(res_app.data['status'], 'approved')
        self.assertTrue(Hospital.objects.filter(registration_number='REG-D-999').exists())
        self.assertTrue(PlatformAuditLog.objects.filter(action='REGISTRATION_APPROVED').exists())

    def test_08_suspended_hospital_blocked_immediately(self):
        # Platform Super Admin suspends Hospital C
        self.client.force_authenticate(user=self.platform_admin_user)
        res_susp = self.client.patch(f'/api/v1/platform/hospitals/{self.hosp_c.id}/', {'status': 'SUSPENDED'}, format='json')
        self.assertEqual(res_susp.status_code, 200)

        # Hospital C admin is now blocked from operational endpoints
        self.client.force_authenticate(user=self.admin_c_user)
        res_ops = self.client.get('/api/v1/core/patients/')
        self.assertEqual(res_ops.status_code, 403)

    def test_09_tenant_settings_independent_per_hospital(self):
        self.client.force_authenticate(user=self.admin_a_user)
        res = self.client.patch(
            '/api/v1/platform/tenant/settings/',
            {'settings_json': {'working_hours': '07:00 - 22:00'}, 'onboarding_completed': True},
            format='json',
        )
        self.assertEqual(res.status_code, 200)
        self.hosp_a.refresh_from_db()
        self.hosp_b.refresh_from_db()
        self.assertEqual(self.hosp_a.settings_json.get('working_hours'), '07:00 - 22:00')
        self.assertNotEqual(self.hosp_b.settings_json.get('working_hours'), '07:00 - 22:00')

    def test_10_background_job_tenant_context_isolation(self):
        self.assertIsNone(get_current_hospital_id())
        with tenant_context(hospital_id=self.hosp_a.id):
            self.assertEqual(get_current_hospital_id(), str(self.hosp_a.id))
            with tenant_context(hospital_id=self.hosp_b.id):
                self.assertEqual(get_current_hospital_id(), str(self.hosp_b.id))
            self.assertEqual(get_current_hospital_id(), str(self.hosp_a.id))
        self.assertIsNone(get_current_hospital_id())

    def test_11_multi_hospital_staff_directory_and_user_isolation(self):
        # Hospital A admin sees Hospital A staff (including Dr. Ravi) and NEVER Hospital B-only staff
        self.client.force_authenticate(user=self.admin_a_user)
        res_a = self.client.get('/api/v1/auth/staff/', HTTP_X_HOSPITAL_ID=str(self.hosp_a.id))
        self.assertEqual(res_a.status_code, 200)
        emails_a = {item['user_profile']['email'] for item in res_a.data}
        self.assertIn('doc@hospa.com', emails_a)
        self.assertIn('dr.ravi@multi.com', emails_a)
        self.assertNotIn('admin@hospb.com', emails_a)

        # Cross-tenant branch filter on /api/v1/auth/staff/ must be rejected (403)
        res_cross = self.client.get(
            f'/api/v1/auth/staff/?branch_id={self.branch_b.id}',
            HTTP_X_HOSPITAL_ID=str(self.hosp_a.id),
        )
        self.assertEqual(res_cross.status_code, 403)

        # Hospital B admin sees Hospital B staff (including Dr. Ravi via HospitalMembership) and NEVER Hospital A-only staff
        self.client.force_authenticate(user=self.admin_b_user)
        res_b = self.client.get('/api/v1/auth/staff/', HTTP_X_HOSPITAL_ID=str(self.hosp_b.id))
        self.assertEqual(res_b.status_code, 200)
        emails_b = {item['user_profile']['email'] for item in res_b.data}
        self.assertIn('admin@hospb.com', emails_b)
        self.assertIn('dr.ravi@multi.com', emails_b)
        self.assertNotIn('doc@hospa.com', emails_b)

        # /api/v1/auth/users/ returns only Hospital B users and exposes Dr. Ravi's Hospital B role
        res_users_b = self.client.get('/api/v1/auth/users/', HTTP_X_HOSPITAL_ID=str(self.hosp_b.id))
        self.assertEqual(res_users_b.status_code, 200)
        users_b_map = {u['email']: u for u in res_users_b.data}
        self.assertIn('admin@hospb.com', users_b_map)
        self.assertIn('dr.ravi@multi.com', users_b_map)
        self.assertEqual(users_b_map['dr.ravi@multi.com']['role'], RoleEnum.DEPARTMENT_HEAD)
        self.assertEqual(users_b_map['dr.ravi@multi.com']['hospitals_count'], 2)
        self.assertNotIn('doc@hospa.com', users_b_map)

    def test_12_multi_hospital_staff_provisioning_and_cross_hospital_linking(self):
        # Hospital B admin CANNOT provision staff into Hospital A's branch
        self.client.force_authenticate(user=self.admin_b_user)
        res_forbidden = self.client.post(
            '/api/v1/auth/staff/provision/',
            {
                'email': 'intruder@hospb.com',
                'first_name': 'Bad',
                'last_name': 'Actor',
                'role': RoleEnum.DOCTOR,
                'branch_id': str(self.branch_a.id),
                'designation': 'Consultant',
            },
            format='json',
            HTTP_X_HOSPITAL_ID=str(self.hosp_b.id),
        )
        self.assertEqual(res_forbidden.status_code, 403)

        # Hospital B admin CAN link an existing Hospital A doctor (doc@hospa.com) as a visiting specialist in Hospital B
        res_link = self.client.post(
            '/api/v1/auth/staff/provision/',
            {
                'email': 'doc@hospa.com',
                'first_name': 'Arjun',
                'last_name': 'DoctorA',
                'role': RoleEnum.DOCTOR,
                'branch_id': str(self.branch_b.id),
                'department_id': str(self.dept_b.id),
                'designation': 'Visiting Cardiologist',
            },
            format='json',
            HTTP_X_HOSPITAL_ID=str(self.hosp_b.id),
        )
        self.assertEqual(res_link.status_code, 201)
        self.assertTrue(res_link.data.get('multi_hospital_linked'))
        self.assertTrue(
            HospitalMembership.objects.filter(
                user_profile=self.doc_a_prof,
                hospital=self.hosp_b,
                membership_status=MembershipStatus.ACTIVE,
            ).exists()
        )

        # Duplicate linking to the same hospital is rejected with 400
        res_dup = self.client.post(
            '/api/v1/auth/staff/provision/',
            {
                'email': 'doc@hospa.com',
                'first_name': 'Arjun',
                'last_name': 'DoctorA',
                'role': RoleEnum.DOCTOR,
                'branch_id': str(self.branch_b.id),
                'designation': 'Visiting Cardiologist',
            },
            format='json',
            HTTP_X_HOSPITAL_ID=str(self.hosp_b.id),
        )
        self.assertEqual(res_dup.status_code, 400)

    def test_13_public_merugu_hospital_directory_and_portal_endpoints(self):
        # Unauthenticated public directory lists ACTIVE hospitals only
        self.client.force_authenticate(user=None)
        self.hosp_c.status = HospitalStatus.SUSPENDED
        self.hosp_c.save(update_fields=['status'])

        res_list = self.client.get('/api/v1/platform/public/hospitals/')
        self.assertEqual(res_list.status_code, 200)
        codes = {h['code'] for h in res_list.data}
        self.assertIn('HOSP-A', codes)
        self.assertIn('HOSP-B', codes)
        self.assertNotIn('HOSP-C', codes)

        # Search query filters cleanly
        res_search = self.client.get('/api/v1/platform/public/hospitals/?q=Alpha')
        self.assertEqual(res_search.status_code, 200)
        self.assertEqual(len(res_search.data), 1)
        self.assertEqual(res_search.data[0]['code'], 'HOSP-A')

        # Public detail endpoint by hospital code (case-insensitive)
        res_detail = self.client.get('/api/v1/platform/public/hospitals/hosp-a/')
        self.assertEqual(res_detail.status_code, 200)
        self.assertEqual(res_detail.data['name'], 'Hospital Alpha')
        self.assertEqual(len(res_detail.data['branches']), 1)
        self.assertEqual(len(res_detail.data['departments']), 1)

        # Suspended hospital returns 404 on public portal
        res_suspended = self.client.get('/api/v1/platform/public/hospitals/HOSP-C/')
        self.assertEqual(res_suspended.status_code, 404)

    def test_14_demo_request_submission_and_super_admin_inbox(self):
        # 1. Public visitor submits a demo request on Merugu
        self.client.force_authenticate(user=None)
        res_sub = self.client.post(
            '/api/v1/platform/demo-request/',
            {
                'full_name': 'Dr. Priya Nair',
                'work_email': 'priya@citycare.in',
                'phone': '+91 9876543210',
                'hospital_name': 'City Care Hospital',
                'hospital_type': 'MULTI_SPECIALTY',
                'bed_capacity': '50-200 Beds',
                'city': 'Bengaluru',
                'message': 'Interested in OPD, IPD, and ABDM integration.',
            },
            format='json',
        )
        self.assertEqual(res_sub.status_code, 201)
        req_id = res_sub.data['demo_request']['id']

        # 2. Regular Doctor cannot view demo requests inbox (403)
        self.client.force_authenticate(user=self.doc_a_user)
        res_doc = self.client.get('/api/v1/platform/demo-requests/')
        self.assertEqual(res_doc.status_code, 403)

        # 3. Super Admin CAN view and update the demo request status + notes
        self.client.force_authenticate(user=self.admin_a_user)
        res_list = self.client.get('/api/v1/platform/demo-requests/')
        self.assertEqual(res_list.status_code, 200)
        self.assertTrue(any(r['id'] == req_id for r in res_list.data))

        res_patch = self.client.patch(
            f'/api/v1/platform/demo-requests/{req_id}/',
            {'status': 'DEMO_SCHEDULED', 'admin_notes': 'Demo scheduled for Friday 3 PM'},
            format='json',
        )
        self.assertEqual(res_patch.status_code, 200)
        self.assertEqual(res_patch.data['status'], 'DEMO_SCHEDULED')
        self.assertEqual(res_patch.data['admin_notes'], 'Demo scheduled for Friday 3 PM')

    def test_15_central_license_api_and_razorpay_webhook_idempotency(self):
        import hashlib
        import hmac
        import json
        from django.conf import settings

        # 1. Authenticated Hospital A admin fetches signed short-lived license status token
        self.client.force_authenticate(user=self.admin_a_user)
        res_lic = self.client.get('/api/v1/platform/license/status/', HTTP_X_HOSPITAL_ID=str(self.hosp_a.id))
        self.assertEqual(res_lic.status_code, 200)
        self.assertEqual(res_lic.data['claims']['product_code'], 'HMIS')
        self.assertTrue(res_lic.data['claims']['access_allowed'])
        token = res_lic.data['license_token']

        # 2. Verify signed license token server-side
        res_ver = self.client.post('/api/v1/platform/license/verify/', {'license_token': token}, format='json')
        self.assertEqual(res_ver.status_code, 200)
        self.assertTrue(res_ver.data['valid'])

        # 3. Tampered license token rejected with 401
        res_bad = self.client.post('/api/v1/platform/license/verify/', {'license_token': token + 'tampered'}, format='json')
        self.assertEqual(res_bad.status_code, 401)

        # 4. Unsigned Razorpay webhook rejected with 401
        self.client.force_authenticate(user=None)
        body = json.dumps({
            'event': 'subscription.charged',
            'payload': {
                'payment': {
                    'entity': {
                        'id': 'pay_TEST_IDEMP_001',
                        'amount': 299900,
                        'currency': 'INR',
                        'notes': {'hospital_id': str(self.hosp_a.id)},
                    }
                }
            },
        }).encode('utf-8')
        res_unsigned = self.client.post(
            '/api/v1/platform/webhooks/razorpay-subscription/',
            data=body,
            content_type='application/json',
        )
        self.assertEqual(res_unsigned.status_code, 401)

        # 5. Valid HMAC-SHA256 Razorpay webhook activates/renews subscription & is idempotent on replay
        sig = hmac.new(settings.RAZORPAY_WEBHOOK_SECRET.encode('utf-8'), body, hashlib.sha256).hexdigest()
        res_ok = self.client.post(
            '/api/v1/platform/webhooks/razorpay-subscription/',
            data=body,
            content_type='application/json',
            HTTP_X_RAZORPAY_SIGNATURE=sig,
        )
        self.assertEqual(res_ok.status_code, 200)
        self.assertEqual(res_ok.data['status'], 'activated')

        # Replay same webhook -> idempotent ('already_processed')
        res_replay = self.client.post(
            '/api/v1/platform/webhooks/razorpay-subscription/',
            data=body,
            content_type='application/json',
            HTTP_X_RAZORPAY_SIGNATURE=sig,
        )
        self.assertEqual(res_replay.status_code, 200)
        self.assertEqual(res_replay.data['status'], 'already_processed')
