import re
import uuid
from datetime import timedelta
from decimal import Decimal
from django.db import transaction, connection
from django.db.models import Sum, Q
from django.utils import timezone
from rest_framework import status
from rest_framework.views import APIView
from rest_framework.response import Response
from rest_framework.permissions import AllowAny, IsAuthenticated

from apps.core.models import Hospital, Branch, Department, HospitalStatus
from apps.authentication.models import (
    Role, RoleEnum, UserProfile, StaffProfile, PatientProfile,
    HospitalMembership, MembershipStatus, StaffStatus,
)
from apps.authentication.permissions import IsPlatformSuperAdmin, resolve_user_profile
from apps.saas_platform.models import (
    SubscriptionPlan,
    HospitalSubscription,
    SubscriptionPaymentRecord,
    HospitalRegistrationRequest,
    PlatformAuditLog,
    RegistrationStatus,
    SubscriptionStatus,
    DemoRequest,
    DemoRequestStatus,
)
from apps.saas_platform.serializers import (
    SubscriptionPlanSerializer,
    HospitalSubscriptionSerializer,
    SubscriptionPaymentRecordSerializer,
    HospitalTenantSerializer,
    HospitalRegistrationRequestSerializer,
    PlatformAuditLogSerializer,
    DemoRequestSerializer,
)


def _record_platform_audit(request, action, entity_type, entity_id='', target_hospital=None, details=None):
    prof = resolve_user_profile(request)
    PlatformAuditLog.objects.create(
        actor_user_id=prof.supabase_user_id if prof else None,
        actor_email=prof.email if prof else (getattr(request.user, 'email', '') or 'system'),
        action=action,
        target_hospital=target_hospital,
        entity_type=entity_type,
        entity_id=str(entity_id),
        ip_address=request.META.get('REMOTE_ADDR') or None,
        details=details or {},
    )


def _generate_hospital_code(hospital_name: str) -> str:
    clean = re.sub(r'[^A-Za-z0-9]+', '', hospital_name or 'HOSP').upper()[:8] or 'HOSP'
    suffix = uuid.uuid4().hex[:4].upper()
    code = f"{clean}-{suffix}"
    while Hospital.objects.filter(code=code).exists():
        code = f"{clean}-{uuid.uuid4().hex[:4].upper()}"
    return code


# ==============================================================================
# PUBLIC SELF-SERVICE REGISTRATION & PLAN CATALOG
# ==============================================================================

class PublicSubscriptionPlanListView(APIView):
    """Publicly lists active subscription plans for the Hospital Registration page."""
    permission_classes = [AllowAny]

    def get(self, request):
        plans = SubscriptionPlan.objects.filter(is_active=True, is_public=True)
        return Response(SubscriptionPlanSerializer(plans, many=True).data)


class PublicHospitalDirectoryView(APIView):
    """
    Public read-only directory of ACTIVE hospitals on the Merugu SaaS platform.
    Returns strictly non-PHI public profile information for the 'Find Your Hospital' selector.
    """
    permission_classes = [AllowAny]

    def get(self, request):
        qs = Hospital.objects.filter(status=HospitalStatus.ACTIVE, is_active=True).order_by('name')
        q = (request.query_params.get('q') or '').strip()
        if q:
            qs = qs.filter(
                Q(name__icontains=q) |
                Q(code__icontains=q) |
                Q(city__icontains=q) |
                Q(state__icontains=q) |
                Q(hospital_type__icontains=q)
            )
        results = []
        for h in qs[:50]:
            results.append({
                'id': str(h.id),
                'name': h.name,
                'code': h.code,
                'hospital_type': h.hospital_type,
                'city': h.city,
                'state': h.state,
                'country': h.country,
                'logo_url': h.logo_url,
                'website': h.website,
                'contact_phone': h.contact_phone,
                'contact_email': h.contact_email,
                'branches_count': h.branches.filter(is_active=True).count(),
                'departments_count': h.departments.filter(is_active=True).count(),
            })
        return Response(results, status=status.HTTP_200_OK)


class PublicHospitalDetailView(APIView):
    """
    Public read-only hospital profile by hospital code (case-insensitive) for /h/:hospitalCode.
    Returns strictly non-PHI hospital branding, branches, and departments.
    """
    permission_classes = [AllowAny]

    def get(self, request, code):
        clean_code = (code or '').strip()
        hospital = Hospital.objects.filter(
            code__iexact=clean_code,
            status=HospitalStatus.ACTIVE,
            is_active=True,
        ).first()
        if not hospital:
            # Allow UUID fallback if a link uses hospital ID
            try:
                hospital = Hospital.objects.filter(
                    id=uuid.UUID(clean_code),
                    status=HospitalStatus.ACTIVE,
                    is_active=True,
                ).first()
            except (ValueError, TypeError):
                hospital = None

        if not hospital:
            return Response(
                {'error': f"Hospital '{clean_code}' was not found or is not currently active."},
                status=status.HTTP_404_NOT_FOUND,
            )

        branches = [
            {
                'id': str(b.id),
                'name': b.name,
                'code': b.code,
                'city': b.city,
                'state': b.state,
                'address': ', '.join(filter(None, [b.address_line1, b.address_line2])),
                'phone': b.phone,
                'email': b.email,
                'is_headquarters': b.is_main_branch,
            }
            for b in hospital.branches.filter(is_active=True).order_by('-is_main_branch', 'name')
        ]

        departments = [
            {
                'id': str(d.id),
                'name': d.name,
                'code': d.code,
                'branch_id': str(d.branch_id) if d.branch_id else None,
            }
            for d in hospital.departments.filter(is_active=True).order_by('name')
        ]

        return Response(
            {
                'id': str(hospital.id),
                'name': hospital.name,
                'code': hospital.code,
                'hospital_type': hospital.hospital_type,
                'city': hospital.city,
                'state': hospital.state,
                'country': hospital.country,
                'address': getattr(hospital, 'address', '') or ', '.join(filter(None, [getattr(hospital, 'address_line1', ''), getattr(hospital, 'address_line2', '')])),
                'logo_url': hospital.logo_url,
                'website': hospital.website,
                'contact_phone': hospital.contact_phone,
                'contact_email': hospital.contact_email,
                'currency': hospital.currency,
                'timezone': hospital.timezone,
                'branches': branches,
                'departments': departments,
            },
            status=status.HTTP_200_OK,
        )


class HospitalRegistrationSubmitView(APIView):
    """
    Public self-service hospital registration endpoint.
    Prevents duplicate registrations by registration_number or pending email.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = HospitalRegistrationRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        data = serializer.validated_data

        reg_no = (data.get('registration_number') or '').strip()
        email = (data.get('email') or '').strip().lower()

        # Duplicate protection
        if reg_no and (
            Hospital.objects.filter(registration_number__iexact=reg_no).exists()
            or HospitalRegistrationRequest.objects.filter(
                registration_number__iexact=reg_no,
                status__in=[RegistrationStatus.PENDING, RegistrationStatus.APPROVED],
            ).exists()
        ):
            return Response(
                {'error': f"A hospital with registration number '{reg_no}' is already registered or pending review."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        if HospitalRegistrationRequest.objects.filter(email__iexact=email, status=RegistrationStatus.PENDING).exists():
            return Response(
                {'error': f"A pending registration application already exists for '{email}'."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        reg = serializer.save(email=email, registration_number=reg_no, status=RegistrationStatus.PENDING)
        return Response(
            {
                'message': 'Hospital registration application submitted successfully. Our platform team will review and activate your tenant environment.',
                'registration': HospitalRegistrationRequestSerializer(reg).data,
            },
            status=status.HTTP_201_CREATED,
        )


class PublicDemoRequestSubmitView(APIView):
    """
    Public B2B SaaS Demo Request submission endpoint for the Merugu landing page.
    """
    permission_classes = [AllowAny]

    def post(self, request):
        serializer = DemoRequestSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        demo_req = serializer.save(
            work_email=(serializer.validated_data.get('work_email') or '').strip().lower(),
            status=DemoRequestStatus.NEW,
        )
        return Response(
            {
                'message': 'Thank you! Your Merugu demo request has been received. Our team will reach out shortly.',
                'demo_request': DemoRequestSerializer(demo_req).data,
            },
            status=status.HTTP_201_CREATED,
        )


def _is_super_admin_or_platform_admin(request):
    if getattr(request.user, 'is_superuser', False) or getattr(request, 'is_platform_super_admin', False):
        return True
    prof = resolve_user_profile(request)
    active_m = getattr(request, 'active_membership', None)
    eff_role = (
        active_m.role.name if (active_m and active_m.role)
        else (prof.role.name if (prof and prof.role) else None)
    )
    return eff_role in [RoleEnum.PLATFORM_SUPER_ADMIN, RoleEnum.SUPER_ADMIN]


class SuperAdminDemoRequestListView(APIView):
    """
    Lists incoming Merugu demo requests for Super Admin and Platform Super Admin.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _is_super_admin_or_platform_admin(request):
            return Response(
                {'error': 'Access denied. Only Super Administrators can view demo requests.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        qs = DemoRequest.objects.all()
        status_filter = request.query_params.get('status')
        if status_filter and status_filter != 'ALL':
            qs = qs.filter(status=status_filter)
        return Response(DemoRequestSerializer(qs, many=True).data, status=status.HTTP_200_OK)


class SuperAdminDemoRequestDetailView(APIView):
    """
    Allows Super Admin / Platform Super Admin to update status and notes on a demo request.
    """
    permission_classes = [IsAuthenticated]

    def patch(self, request, pk):
        if not _is_super_admin_or_platform_admin(request):
            return Response(
                {'error': 'Access denied. Only Super Administrators can manage demo requests.'},
                status=status.HTTP_403_FORBIDDEN,
            )
        demo_req = DemoRequest.objects.filter(id=pk).first()
        if not demo_req:
            return Response({'error': 'Demo request not found.'}, status=status.HTTP_404_NOT_FOUND)

        prof = resolve_user_profile(request)
        actor_email = prof.email if prof else (getattr(request.user, 'email', '') or 'admin')

        new_status = request.data.get('status')
        if new_status and new_status in DemoRequestStatus.values:
            demo_req.status = new_status
        if 'admin_notes' in request.data:
            demo_req.admin_notes = request.data.get('admin_notes') or ''

        demo_req.handled_by_email = actor_email
        demo_req.handled_at = timezone.now()
        demo_req.save()

        _record_platform_audit(
            request,
            action='DEMO_REQUEST_UPDATED',
            entity_type='DemoRequest',
            entity_id=str(demo_req.id),
            details={'hospital_name': demo_req.hospital_name, 'status': demo_req.status},
        )
        return Response(DemoRequestSerializer(demo_req).data, status=status.HTTP_200_OK)


# ==============================================================================
# PLATFORM SUPER ADMIN DASHBOARD & GOVERNANCE
# ==============================================================================

class PlatformDashboardView(APIView):
    """
    SaaS Platform Super Admin executive metrics.
    Returns platform-wide aggregate statistics ONLY (never exposes patient clinical PHI).
    """
    permission_classes = [IsAuthenticated, IsPlatformSuperAdmin]

    def get(self, request):
        today = timezone.localdate()
        in_30_days = today + timedelta(days=30)

        hospitals_qs = Hospital.objects.all()
        total_hospitals = hospitals_qs.count()
        active_hospitals = hospitals_qs.filter(status=HospitalStatus.ACTIVE, is_active=True).count()
        suspended_hospitals = hospitals_qs.filter(status=HospitalStatus.SUSPENDED).count()
        pending_registrations = HospitalRegistrationRequest.objects.filter(status=RegistrationStatus.PENDING).count()

        total_users = UserProfile.objects.count()
        total_doctors = StaffProfile.objects.filter(user_profile__role__name=RoleEnum.DOCTOR).count()
        total_patients = PatientProfile.objects.count()

        active_subs = HospitalSubscription.objects.select_related('plan', 'hospital').filter(
            status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIAL]
        )
        mrr = Decimal('0.00')
        for s in active_subs:
            price = s.effective_price or Decimal('0.00')
            if s.billing_cycle == 'ANNUAL':
                mrr += (price / Decimal('12'))
            elif s.billing_cycle == 'QUARTERLY':
                mrr += (price / Decimal('3'))
            else:
                mrr += price

        expiring_subs = active_subs.filter(expiry_date__range=[today, in_30_days])
        expired_subs_count = HospitalSubscription.objects.filter(
            Q(status__in=[SubscriptionStatus.EXPIRED, SubscriptionStatus.PAST_DUE]) |
            Q(expiry_date__lt=today, status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIAL])
        ).count()
        payment_failures_count = SubscriptionPaymentRecord.objects.filter(payment_status='FAILED').count()
        new_demo_requests = DemoRequest.objects.filter(status=DemoRequestStatus.NEW).count()

        plan_distribution = []
        for p in SubscriptionPlan.objects.filter(is_active=True).order_by('display_order', 'price_amount'):
            plan_distribution.append({
                'plan_code': p.code,
                'plan_name': p.name,
                'product_code': p.product_code,
                'price_amount': float(p.price_amount),
                'hospitals_count': Hospital.objects.filter(subscription_plan=p).count(),
                'active_subscriptions': HospitalSubscription.objects.filter(
                    plan=p, status__in=[SubscriptionStatus.ACTIVE, SubscriptionStatus.TRIAL]
                ).count(),
            })

        # System health check
        db_ok = True
        try:
            connection.ensure_connection()
        except Exception:
            db_ok = False

        recent_audits = PlatformAuditLog.objects.select_related('target_hospital').all()[:20]

        return Response({
            'as_of': timezone.now().isoformat(),
            'kpis': {
                'total_hospitals': total_hospitals,
                'active_hospitals': active_hospitals,
                'pending_registrations': pending_registrations,
                'suspended_hospitals': suspended_hospitals,
                'total_users': total_users,
                'total_doctors': total_doctors,
                'total_patients': total_patients,
                'active_subscriptions': active_subs.count(),
                'expired_subscriptions': expired_subs_count,
                'payment_failures': payment_failures_count,
                'new_demo_requests': new_demo_requests,
                'monthly_recurring_revenue': float(round(mrr, 2)),
                'expiring_subscriptions_30d': expiring_subs.count(),
            },
            'plan_distribution': plan_distribution,
            'system_health': {
                'database': 'connected' if db_ok else 'degraded',
                'api_status': 'healthy',
                'rls_enforced': connection.vendor == 'postgresql',
            },
            'expiring_subscriptions': HospitalSubscriptionSerializer(expiring_subs[:10], many=True).data,
            'recent_audit_logs': PlatformAuditLogSerializer(recent_audits, many=True).data,
        })


class PlatformHospitalListView(APIView):
    permission_classes = [IsAuthenticated, IsPlatformSuperAdmin]

    def get(self, request):
        status_filter = request.query_params.get('status')
        qs = Hospital.objects.select_related('subscription_plan').prefetch_related('branches', 'memberships').order_by('-created_at')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return Response(HospitalTenantSerializer(qs, many=True).data)


class PlatformHospitalDetailView(APIView):
    permission_classes = [IsAuthenticated, IsPlatformSuperAdmin]

    def get(self, request, pk):
        hosp = Hospital.objects.select_related('subscription_plan').filter(id=pk).first()
        if not hosp:
            return Response({'error': 'Hospital tenant not found.'}, status=status.HTTP_404_NOT_FOUND)
        subs = HospitalSubscription.objects.select_related('plan').filter(hospital=hosp)
        return Response({
            'hospital': HospitalTenantSerializer(hosp).data,
            'subscriptions': HospitalSubscriptionSerializer(subs, many=True).data,
        })

    @transaction.atomic
    def patch(self, request, pk):
        hosp = Hospital.objects.filter(id=pk).first()
        if not hosp:
            return Response({'error': 'Hospital tenant not found.'}, status=status.HTTP_404_NOT_FOUND)

        old_status = hosp.status
        allowed_fields = ['status', 'subscription_plan', 'bed_capacity', 'branch_limit', 'is_active']
        update_data = {k: v for k, v in request.data.items() if k in allowed_fields}

        if 'status' in update_data:
            new_status = update_data['status']
            if new_status not in [c[0] for c in HospitalStatus.choices]:
                return Response({'error': 'Invalid hospital status.'}, status=status.HTTP_400_BAD_REQUEST)
            hosp.status = new_status
            hosp.is_active = (new_status == HospitalStatus.ACTIVE)
        if 'subscription_plan' in update_data:
            hosp.subscription_plan_id = update_data['subscription_plan'] or None
        if 'bed_capacity' in update_data:
            hosp.bed_capacity = int(update_data['bed_capacity'])
        if 'branch_limit' in update_data:
            hosp.branch_limit = int(update_data['branch_limit'])
        hosp.save()

        _record_platform_audit(
            request,
            action='TENANT_UPDATED',
            entity_type='Hospital',
            entity_id=hosp.id,
            target_hospital=hosp,
            details={'old_status': old_status, 'new_status': hosp.status, 'changes': update_data},
        )
        return Response(HospitalTenantSerializer(hosp).data)


def _is_super_admin_or_platform(request) -> bool:
    if getattr(request.user, 'is_superuser', False):
        return True
    prof = resolve_user_profile(request)
    role_name = getattr(request, 'active_role_name', None) or (
        prof.role.name if prof and prof.role else None
    )
    return bool(
        (prof and getattr(prof, 'is_platform_super_admin', False))
        or role_name in (RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN, 'PLATFORM_SUPER_ADMIN')
    )


class PlatformRegistrationListView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        if not _is_super_admin_or_platform(request):
            return Response({'error': 'Only Super Admin or Platform Super Admin can view hospital registrations.'}, status=status.HTTP_403_FORBIDDEN)
        status_filter = request.query_params.get('status')
        qs = HospitalRegistrationRequest.objects.select_related('requested_plan', 'provisioned_hospital')
        if status_filter:
            qs = qs.filter(status=status_filter)
        return Response(HospitalRegistrationRequestSerializer(qs, many=True).data)


class PlatformRegistrationReviewView(APIView):
    """
    Approves or rejects a pending hospital registration.
    On approval, atomically provisions:
      1. Hospital tenant
      2. Main Branch & starter Departments
      3. Initial HospitalSubscription
      4. First HOSPITAL_ADMIN Supabase Auth + Django User + UserProfile + StaffProfile + HospitalMembership
    """
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request, pk):
        if not _is_super_admin_or_platform(request):
            return Response({'error': 'Only Super Admin or Platform Super Admin can review hospital registrations.'}, status=status.HTTP_403_FORBIDDEN)
        reg = HospitalRegistrationRequest.objects.select_related('requested_plan').filter(id=pk).first()
        if not reg:
            return Response({'error': 'Registration application not found.'}, status=status.HTTP_404_NOT_FOUND)
        if reg.status != RegistrationStatus.PENDING:
            return Response({'error': f'Application has already been {reg.status.lower()}.'}, status=status.HTTP_400_BAD_REQUEST)

        decision = (request.data.get('decision') or '').upper()
        notes = request.data.get('review_notes', '')
        reviewer = resolve_user_profile(request)
        reviewer_email = reviewer.email if reviewer else (getattr(request.user, 'email', '') or 'platform.admin')

        if decision == 'REJECT':
            reg.status = RegistrationStatus.REJECTED
            reg.reviewed_by_email = reviewer_email
            reg.reviewed_at = timezone.now()
            reg.review_notes = notes
            reg.save()
            _record_platform_audit(
                request,
                action='REGISTRATION_REJECTED',
                entity_type='HospitalRegistrationRequest',
                entity_id=reg.id,
                details={'hospital_name': reg.hospital_name, 'reason': notes},
            )
            return Response({'status': 'rejected', 'registration': HospitalRegistrationRequestSerializer(reg).data})

        if decision != 'APPROVE':
            return Response({'error': "decision must be 'APPROVE' or 'REJECT'."}, status=status.HTTP_400_BAD_REQUEST)

        # Resolve plan
        plan_id = request.data.get('plan_id') or reg.requested_plan_id
        plan = SubscriptionPlan.objects.filter(id=plan_id).first() if plan_id else SubscriptionPlan.objects.filter(code='BASIC').first()

        # 1. Create Hospital Tenant
        hosp_code = _generate_hospital_code(reg.hospital_name)
        hospital = Hospital.objects.create(
            name=reg.hospital_name,
            code=hosp_code,
            legal_name=reg.hospital_name,
            hospital_type=reg.hospital_type or 'MULTI_SPECIALTY',
            registration_number=reg.registration_number,
            contact_email=reg.email,
            contact_phone=reg.phone,
            address_line1=reg.address[:255],
            city=reg.city,
            state=reg.state,
            postal_code='000000',
            country=reg.country or 'India',
            status=HospitalStatus.ACTIVE,
            subscription_plan=plan,
            bed_capacity=reg.number_of_beds,
            branch_limit=max(reg.number_of_branches, plan.max_branches if plan else 1),
            onboarding_completed=False,
        )

        # 2. Create Main Branch + Starter Departments
        main_branch = Branch.objects.create(
            hospital=hospital,
            name=f"{reg.hospital_name} - Main Branch",
            code=f"{hosp_code}-MAIN",
            is_main_branch=True,
            phone=reg.phone,
            email=reg.email,
            address_line1=reg.address[:255],
            city=reg.city,
            state=reg.state,
            postal_code='000000',
            country=reg.country or 'India',
        )
        for d_name, d_code in [('General Medicine', 'GEN-MED'), ('Emergency', 'EMERG'), ('Administration', 'ADMIN')]:
            Department.objects.create(hospital=hospital, branch=main_branch, name=d_name, code=d_code)

        # 3. Create Trial/Active Subscription
        today = timezone.localdate()
        if plan:
            HospitalSubscription.objects.create(
                hospital=hospital,
                plan=plan,
                status=SubscriptionStatus.TRIAL,
                billing_cycle=plan.billing_cycle,
                start_date=today,
                expiry_date=today + timedelta(days=30),
                custom_enabled_modules=reg.required_modules or [],
                notes='Auto-provisioned upon registration approval.',
            )

        # 4. Provision First Hospital Administrator with real Supabase Auth credentials
        from django.contrib.auth import get_user_model
        from apps.authentication.supabase_admin import (
            create_or_update_supabase_user,
            generate_secure_password,
        )

        admin_role, _ = Role.objects.get_or_create(
            name=RoleEnum.HOSPITAL_ADMIN,
            defaults={'display_name': 'Hospital Administrator'},
        )
        name_parts = (reg.contact_person or 'Hospital Admin').strip().split(' ', 1)
        first_name = name_parts[0]
        last_name = name_parts[1] if len(name_parts) > 1 else 'Admin'
        admin_email = (request.data.get('admin_email') or reg.email).strip().lower()
        admin_password = (request.data.get('admin_password') or '').strip() or generate_secure_password('Merugu')

        supabase_uid, supabase_synced = create_or_update_supabase_user(
            email=admin_email,
            password=admin_password,
            first_name=first_name,
            last_name=last_name,
            role=RoleEnum.HOSPITAL_ADMIN,
        )

        DjangoUser = get_user_model()
        dj_user, _ = DjangoUser.objects.get_or_create(
            username=str(supabase_uid),
            defaults={'email': admin_email, 'first_name': first_name, 'last_name': last_name, 'is_active': True},
        )
        dj_user.email = admin_email
        dj_user.first_name = first_name
        dj_user.last_name = last_name
        dj_user.is_active = True
        dj_user.set_password(admin_password)
        dj_user.save()

        admin_profile, created_user = UserProfile.objects.update_or_create(
            email=admin_email,
            defaults={
                'supabase_user_id': supabase_uid,
                'first_name': first_name,
                'last_name': last_name,
                'phone_number': reg.phone,
                'role': admin_role,
                'is_verified': True,
                'is_active': True,
            },
        )
        emp_id = f"ADM-{hosp_code}"
        if not hasattr(admin_profile, 'staff_profile'):
            StaffProfile.objects.create(
                user_profile=admin_profile,
                hospital=hospital,
                branch=main_branch,
                employee_id=emp_id,
                designation='Hospital Administrator',
                status=StaffStatus.ACTIVE,
            )

        HospitalMembership.objects.get_or_create(
            hospital=hospital,
            user_profile=admin_profile,
            defaults={
                'role': admin_role,
                'branch': main_branch,
                'employee_id': emp_id,
                'membership_status': MembershipStatus.ACTIVE,
                'is_primary': created_user,
            },
        )

        # 5. Update registration & audit
        reg.status = RegistrationStatus.APPROVED
        reg.reviewed_by_email = reviewer_email
        reg.reviewed_at = timezone.now()
        reg.review_notes = notes
        reg.provisioned_hospital = hospital
        reg.save()

        _record_platform_audit(
            request,
            action='REGISTRATION_APPROVED',
            entity_type='Hospital',
            entity_id=hospital.id,
            target_hospital=hospital,
            details={'registration_id': str(reg.id), 'admin_email': admin_profile.email, 'plan': plan.code if plan else None},
        )

        return Response(
            {
                'status': 'approved',
                'hospital': HospitalTenantSerializer(hospital).data,
                'admin_email': admin_profile.email,
                'admin_credentials': {
                    'email': admin_profile.email,
                    'password': admin_password,
                    'employee_id': emp_id,
                    'full_name': admin_profile.full_name,
                    'supabase_synced': supabase_synced,
                },
                'registration': HospitalRegistrationRequestSerializer(reg).data,
            },
            status=status.HTTP_201_CREATED,
        )


class PlatformPlanListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsPlatformSuperAdmin]

    def get(self, request):
        return Response(SubscriptionPlanSerializer(SubscriptionPlan.objects.all(), many=True).data)

    def post(self, request):
        serializer = SubscriptionPlanSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        plan = serializer.save()
        _record_platform_audit(request, 'PLAN_CREATED', 'SubscriptionPlan', plan.id, details={'code': plan.code})
        return Response(SubscriptionPlanSerializer(plan).data, status=status.HTTP_201_CREATED)


class PlatformPlanDetailView(APIView):
    permission_classes = [IsAuthenticated, IsPlatformSuperAdmin]

    def patch(self, request, pk):
        plan = SubscriptionPlan.objects.filter(id=pk).first()
        if not plan:
            return Response({'error': 'Plan not found.'}, status=status.HTTP_404_NOT_FOUND)
        serializer = SubscriptionPlanSerializer(plan, data=request.data, partial=True)
        serializer.is_valid(raise_exception=True)
        plan = serializer.save()
        _record_platform_audit(request, 'PLAN_UPDATED', 'SubscriptionPlan', plan.id, details={'code': plan.code})
        return Response(SubscriptionPlanSerializer(plan).data)


class PlatformSubscriptionListCreateView(APIView):
    permission_classes = [IsAuthenticated, IsPlatformSuperAdmin]

    def get(self, request):
        qs = HospitalSubscription.objects.select_related('hospital', 'plan').all()
        hospital_id = request.query_params.get('hospital_id')
        if hospital_id:
            qs = qs.filter(hospital_id=hospital_id)
        return Response(HospitalSubscriptionSerializer(qs, many=True).data)

    def post(self, request):
        serializer = HospitalSubscriptionSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        sub = serializer.save()
        sub.hospital.subscription_plan = sub.plan
        sub.hospital.save(update_fields=['subscription_plan', 'updated_at'])
        _record_platform_audit(
            request, 'SUBSCRIPTION_ASSIGNED', 'HospitalSubscription', sub.id,
            target_hospital=sub.hospital, details={'plan': sub.plan.code, 'status': sub.status},
        )
        return Response(HospitalSubscriptionSerializer(sub).data, status=status.HTTP_201_CREATED)


class PlatformAuditLogListView(APIView):
    permission_classes = [IsAuthenticated, IsPlatformSuperAdmin]

    def get(self, request):
        qs = PlatformAuditLog.objects.select_related('target_hospital').all()[:100]
        return Response(PlatformAuditLogSerializer(qs, many=True).data)


# ==============================================================================
# TENANT-LEVEL ONBOARDING & SETTINGS (HOSPITAL_ADMIN / SUPER_ADMIN)
# ==============================================================================

class TenantSettingsView(APIView):
    """
    Allows an authorized Hospital Admin / Super Admin to view and independently configure
    their own hospital's operational settings, branding, working hours, tax rules, and onboarding status.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        hospital = getattr(request, 'active_hospital', None)
        if not hospital:
            return Response({'error': 'No active hospital tenant context.'}, status=status.HTTP_400_BAD_REQUEST)
        subs = HospitalSubscription.objects.select_related('plan').filter(hospital=hospital).first()
        branches = Branch.objects.filter(hospital=hospital, is_active=True)
        depts = Department.objects.filter(hospital=hospital, is_active=True)
        return Response({
            'hospital': HospitalTenantSerializer(hospital).data,
            'subscription': HospitalSubscriptionSerializer(subs).data if subs else None,
            'branches': [{'id': str(b.id), 'name': b.name, 'code': b.code, 'city': b.city, 'is_main_branch': b.is_main_branch} for b in branches],
            'departments': [{'id': str(d.id), 'name': d.name, 'code': d.code, 'branch_id': str(d.branch_id)} for d in depts],
        })

    def patch(self, request):
        role_name = getattr(request, 'active_role_name', None)
        if role_name not in (RoleEnum.SUPER_ADMIN, RoleEnum.HOSPITAL_ADMIN):
            return Response({'error': 'Only Hospital Administrators can modify hospital settings.'}, status=status.HTTP_403_FORBIDDEN)
        hospital = getattr(request, 'active_hospital', None)
        if not hospital:
            return Response({'error': 'No active hospital tenant context.'}, status=status.HTTP_400_BAD_REQUEST)

        editable = ['name', 'legal_name', 'tax_identifier', 'contact_email', 'contact_phone', 'website', 'logo_url',
                    'address_line1', 'address_line2', 'city', 'state', 'postal_code', 'currency', 'timezone',
                    'onboarding_completed', 'settings_json']
        for field in editable:
            if field in request.data:
                if field == 'settings_json' and isinstance(request.data[field], dict):
                    merged = dict(hospital.settings_json or {})
                    merged.update(request.data[field])
                    setattr(hospital, field, merged)
                else:
                    setattr(hospital, field, request.data[field])
        hospital.save()
        return Response(HospitalTenantSerializer(hospital).data)


class ServedHospitalsMetricsView(APIView):
    """
    Privacy-preserving aggregate metrics of all hospitals served on the platform.
    Accessible ONLY to SUPER_ADMIN / PLATFORM_SUPER_ADMIN.
    Returns strictly numerical counts (beds, branches, staff accounts, doctors, patients)
    and subscription plan metadata — ZERO patient PHI or clinical records.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        prof = resolve_user_profile(request)
        role_name = getattr(request, 'active_role_name', None) or (
            prof.role.name if prof and prof.role else None
        )
        is_allowed = (
            (prof and getattr(prof, 'is_platform_super_admin', False))
            or role_name in (RoleEnum.SUPER_ADMIN, 'PLATFORM_SUPER_ADMIN')
        )
        if not is_allowed:
            return Response(
                {'error': 'Only Super Admin or Platform Super Admin can view served hospital metrics.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        try:
            from apps.clinical.models import Bed
        except Exception:
            Bed = None

        hospitals = Hospital.objects.all().order_by('-created_at')
        subs_by_hospital = {
            s.hospital_id: s
            for s in HospitalSubscription.objects.select_related('plan').all()
        }

        rows = []
        total_beds = 0
        total_branches = 0
        total_staff = 0
        total_doctors = 0
        total_patients = 0

        for h in hospitals:
            branches_count = Branch.objects.filter(hospital=h, is_active=True).count()
            staff_count = HospitalMembership.objects.filter(
                hospital=h, membership_status=MembershipStatus.ACTIVE
            ).exclude(role__name=RoleEnum.PATIENT).count()
            doctors_count = HospitalMembership.objects.filter(
                hospital=h, membership_status=MembershipStatus.ACTIVE, role__name=RoleEnum.DOCTOR
            ).count()
            patients_count = PatientProfile.objects.filter(hospital=h).count()

            beds_count = 0
            if Bed is not None:
                try:
                    beds_count = Bed.objects.filter(ward__branch__hospital=h).count()
                except Exception:
                    beds_count = 0

            sub = subs_by_hospital.get(h.id)
            plan = (sub.plan if sub and sub.plan else None) or getattr(h, 'subscription_plan', None)
            plan_name = plan.name if plan else 'Standard'
            plan_tier = plan.tier if plan else 'CUSTOM'
            plan_price = float(plan.price_amount) if plan and plan.price_amount is not None else 0.0
            max_beds = plan.max_beds if plan else None
            max_users = plan.max_users if plan else None

            total_beds += beds_count
            total_branches += branches_count
            total_staff += staff_count
            total_doctors += doctors_count
            total_patients += patients_count

            admin_memberships = HospitalMembership.objects.select_related(
                'user_profile', 'user_profile__staff_profile'
            ).filter(
                hospital=h,
                role__name=RoleEnum.HOSPITAL_ADMIN,
            )
            hospital_admins = [
                {
                    'id': str(m.user_profile.id),
                    'full_name': m.user_profile.full_name,
                    'email': m.user_profile.email,
                    'phone_number': m.user_profile.phone_number or '',
                    'employee_id': m.employee_id or getattr(getattr(m.user_profile, 'staff_profile', None), 'employee_id', ''),
                    'status': m.membership_status,
                    'is_active': m.user_profile.is_active,
                }
                for m in admin_memberships
            ]

            rows.append({
                'id': str(h.id),
                'name': h.name,
                'code': h.code,
                'hospital_type': h.hospital_type,
                'city': h.city or '',
                'state': h.state or '',
                'status': h.status,
                'plan_name': plan_name,
                'plan_tier': plan_tier,
                'plan_price': plan_price,
                'subscription_status': sub.status if sub else 'ACTIVE',
                'expires_at': sub.end_date.isoformat() if sub and getattr(sub, 'end_date', None) else None,
                'branches_count': branches_count,
                'beds_count': beds_count,
                'max_beds': max_beds,
                'staff_accounts_count': staff_count,
                'max_users': max_users,
                'doctors_count': doctors_count,
                'patients_count': patients_count,
                'hospital_admins': hospital_admins,
                'created_at': h.created_at.isoformat() if h.created_at else None,
            })

        return Response({
            'summary': {
                'total_hospitals': len(rows),
                'active_hospitals': sum(1 for r in rows if r['status'] == HospitalStatus.ACTIVE),
                'pending_hospitals': sum(1 for r in rows if r['status'] == HospitalStatus.PENDING),
                'suspended_hospitals': sum(1 for r in rows if r['status'] == HospitalStatus.SUSPENDED),
                'total_beds': total_beds,
                'total_branches': total_branches,
                'total_staff_accounts': total_staff,
                'total_doctors': total_doctors,
                'total_patients': total_patients,
            },
            'hospitals': rows,
        }, status=status.HTTP_200_OK)


class SuperAdminRegisterHospitalWithAdminView(APIView):
    """
    Direct Super Admin endpoint to register a new Hospital AND permanently create
    its dedicated Hospital Admin account with unique login credentials in one atomic step.
    """
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        if not _is_super_admin_or_platform(request):
            return Response(
                {'error': 'Only Super Admin or Platform Super Admin can register hospitals and create Hospital Admin accounts.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        data = request.data
        hospital_name = (data.get('hospital_name') or data.get('name') or '').strip()
        admin_email = (data.get('admin_email') or '').strip().lower()
        admin_first_name = (data.get('admin_first_name') or '').strip()
        admin_last_name = (data.get('admin_last_name') or '').strip()
        admin_phone = (data.get('admin_phone') or data.get('contact_phone') or '').strip()

        if not hospital_name:
            return Response({'error': 'hospital_name is required.'}, status=status.HTTP_400_BAD_REQUEST)
        if not admin_email:
            return Response({'error': 'admin_email is required to create the Hospital Admin account.'}, status=status.HTTP_400_BAD_REQUEST)
        if not admin_first_name:
            return Response({'error': 'admin_first_name is required.'}, status=status.HTTP_400_BAD_REQUEST)

        # Enforce unique credentials: admin_email must not already belong to another account
        if UserProfile.objects.filter(email__iexact=admin_email).exists():
            return Response(
                {'error': f"An account with email '{admin_email}' already exists. Please use a unique email for this Hospital Admin."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        from django.contrib.auth import get_user_model
        from apps.authentication.supabase_admin import (
            create_or_update_supabase_user,
            generate_secure_password,
        )

        # Resolve subscription plan
        plan_id = data.get('plan_id') or data.get('requested_plan')
        plan = None
        if plan_id:
            plan = SubscriptionPlan.objects.filter(id=plan_id).first() or SubscriptionPlan.objects.filter(code=str(plan_id)).first()
        if not plan:
            plan = SubscriptionPlan.objects.filter(code='PRO').first() or SubscriptionPlan.objects.first()

        # 1. Create Hospital Tenant
        hosp_code = _generate_hospital_code(hospital_name)
        hospital = Hospital.objects.create(
            name=hospital_name,
            code=hosp_code,
            legal_name=(data.get('legal_name') or hospital_name).strip(),
            hospital_type=(data.get('hospital_type') or 'MULTI_SPECIALTY').strip(),
            registration_number=(data.get('registration_number') or '').strip(),
            contact_email=(data.get('contact_email') or admin_email).strip().lower(),
            contact_phone=(data.get('contact_phone') or admin_phone or '').strip(),
            address_line1=(data.get('address') or data.get('address_line1') or '')[:255],
            city=(data.get('city') or '').strip(),
            state=(data.get('state') or '').strip(),
            postal_code=(data.get('postal_code') or '000000').strip(),
            country=(data.get('country') or 'India').strip(),
            status=HospitalStatus.ACTIVE,
            subscription_plan=plan,
            bed_capacity=int(data.get('bed_capacity') or data.get('number_of_beds') or 50),
            branch_limit=max(int(data.get('branch_limit') or data.get('number_of_branches') or 1), plan.max_branches if plan else 1),
            onboarding_completed=True,
        )

        # 2. Create Main Branch + Starter Departments
        main_branch = Branch.objects.create(
            hospital=hospital,
            name=f"{hospital_name} - Main Branch",
            code=f"{hosp_code}-MAIN",
            is_main_branch=True,
            phone=hospital.contact_phone,
            email=hospital.contact_email,
            address_line1=hospital.address_line1,
            city=hospital.city,
            state=hospital.state,
            postal_code=hospital.postal_code,
            country=hospital.country,
        )
        starter_depts = [
            ('General Medicine', f'{hosp_code}-MED'),
            ('Emergency & Casualty', f'{hosp_code}-EMER'),
            ('Administration', f'{hosp_code}-ADMIN'),
            ('Pharmacy', f'{hosp_code}-PHARM'),
            ('Laboratory & Pathology', f'{hosp_code}-LAB'),
        ]
        admin_dept = None
        for d_name, d_code in starter_depts:
            d = Department.objects.create(hospital=hospital, branch=main_branch, name=d_name, code=d_code)
            if d_name == 'Administration':
                admin_dept = d

        # 3. Create Subscription (including required_modules if specified)
        today = timezone.localdate()
        required_modules = data.get('required_modules') or []
        if not isinstance(required_modules, list):
            required_modules = []
        if plan:
            HospitalSubscription.objects.create(
                hospital=hospital,
                plan=plan,
                status=SubscriptionStatus.ACTIVE,
                billing_cycle=plan.billing_cycle,
                start_date=today,
                expiry_date=today + timedelta(days=365),
                custom_enabled_modules=required_modules,
                notes='Provisioned directly by Super Admin with linked Hospital Admin.',
            )

        # 4. Create Permanently Linked HOSPITAL_ADMIN Account (Supabase Auth + Django + HMS)
        hosp_prefix = ''.join(ch for ch in hospital_name.split()[0] if ch.isalnum())[:12].capitalize() or 'Hospital'
        admin_password = (data.get('admin_password') or '').strip() or generate_secure_password(hosp_prefix)
        admin_role, _ = Role.objects.get_or_create(
            name=RoleEnum.HOSPITAL_ADMIN,
            defaults={'display_name': 'Hospital Administrator'},
        )

        supabase_uid, supabase_synced = create_or_update_supabase_user(
            email=admin_email,
            password=admin_password,
            first_name=admin_first_name,
            last_name=admin_last_name or 'Admin',
            role=RoleEnum.HOSPITAL_ADMIN,
        )

        DjangoUser = get_user_model()
        dj_user, _ = DjangoUser.objects.get_or_create(
            username=str(supabase_uid),
            defaults={
                'email': admin_email,
                'first_name': admin_first_name,
                'last_name': admin_last_name or 'Admin',
                'is_active': True,
            },
        )
        dj_user.email = admin_email
        dj_user.set_password(admin_password)
        dj_user.save()

        admin_profile = UserProfile.objects.create(
            supabase_user_id=supabase_uid,
            email=admin_email,
            first_name=admin_first_name,
            last_name=admin_last_name or 'Admin',
            phone_number=admin_phone,
            role=admin_role,
            is_verified=True,
            is_active=True,
        )

        emp_id = f"ADM-{hosp_code}"
        suffix = 1
        while StaffProfile.objects.filter(employee_id=emp_id).exists():
            emp_id = f"ADM-{hosp_code}-{suffix}"
            suffix += 1

        StaffProfile.objects.create(
            user_profile=admin_profile,
            hospital=hospital,
            branch=main_branch,
            department=admin_dept,
            employee_id=emp_id,
            designation='Hospital Administrator',
            status=StaffStatus.ACTIVE,
            is_on_duty=True,
            joining_date=today,
        )

        HospitalMembership.objects.create(
            hospital=hospital,
            user_profile=admin_profile,
            role=admin_role,
            branch=main_branch,
            department=admin_dept,
            employee_id=emp_id,
            membership_status=MembershipStatus.ACTIVE,
            is_primary=True,
        )

        _record_platform_audit(
            request,
            action='HOSPITAL_AND_ADMIN_CREATED',
            entity_type='Hospital',
            entity_id=hospital.id,
            target_hospital=hospital,
            details={
                'hospital_code': hosp_code,
                'admin_email': admin_email,
                'admin_employee_id': emp_id,
                'plan': plan.code if plan else None,
            },
        )

        return Response(
            {
                'status': 'created',
                'hospital': HospitalTenantSerializer(hospital).data,
                'main_branch': {'id': str(main_branch.id), 'name': main_branch.name, 'code': main_branch.code},
                'admin_credentials': {
                    'id': str(admin_profile.id),
                    'full_name': admin_profile.full_name,
                    'email': admin_email,
                    'password': admin_password,
                    'employee_id': emp_id,
                    'role': RoleEnum.HOSPITAL_ADMIN,
                    'supabase_synced': supabase_synced,
                },
            },
            status=status.HTTP_201_CREATED,
        )
