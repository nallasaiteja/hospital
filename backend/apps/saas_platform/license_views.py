import hashlib
import hmac
import json
import uuid
from datetime import timedelta
from decimal import Decimal
import jwt
from django.conf import settings
from django.db import transaction
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.core.models import Hospital, HospitalStatus
from apps.saas_platform.models import (
    BillingCycle,
    HospitalSubscription,
    PlatformAuditLog,
    SubscriptionPaymentRecord,
    SubscriptionPlan,
    SubscriptionStatus,
)


def _issue_signed_license_token(hospital: Hospital, sub: HospitalSubscription | None) -> dict:
    """
    Issues a short-lived (15 min) server-signed JWT carrying verified tenant entitlements.
    Applications must never trust an indefinite browser-stored license string.
    """
    now = timezone.now()
    exp = now + timedelta(minutes=15)
    today = timezone.localdate()

    in_grace = False
    access_allowed = hospital.status == HospitalStatus.ACTIVE and hospital.is_active
    grace_until = None

    if sub:
        grace_until = sub.expiry_date + timedelta(days=sub.grace_period_days)
        if sub.status in (SubscriptionStatus.SUSPENDED, SubscriptionStatus.CANCELLED):
            access_allowed = False
        elif today > grace_until:
            access_allowed = False
        elif today > sub.expiry_date:
            in_grace = True

    claims = {
        'iss': 'merugu-saas-license-authority',
        'product_code': sub.plan.product_code if sub else 'HMIS',
        'tenant_id': str(hospital.id),
        'hospital_code': hospital.code,
        'plan_code': sub.plan.code if sub else 'UNASSIGNED',
        'subscription_status': sub.status if sub else 'NONE',
        'access_allowed': access_allowed,
        'in_grace_period': in_grace,
        'expiry_date': sub.expiry_date.isoformat() if sub else None,
        'grace_until': grace_until.isoformat() if grace_until else None,
        'enabled_modules': sub.effective_modules if sub else ['*'],
        'limits': {
            'max_branches': sub.plan.max_branches if sub else 1,
            'max_users': sub.plan.max_users if sub else 25,
            'max_beds': sub.plan.max_beds if sub else 50,
            'storage_limit_gb': sub.plan.storage_limit_gb if sub else 10,
        },
        'iat': int(now.timestamp()),
        'exp': int(exp.timestamp()),
    }
    token = jwt.encode(claims, settings.SECRET_KEY, algorithm='HS256')
    return {
        'license_token': token,
        'expires_at': exp.isoformat(),
        'claims': claims,
    }


class LicenseStatusView(APIView):
    """
    Central License Management API: returns live server-verified subscription status,
    usage vs. plan limits, grace period status, and a short-lived signed license token.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        hospital = getattr(request, 'active_hospital', None)
        if not hospital:
            return Response(
                {'error': 'Active hospital tenant context is required for license status.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        sub = (
            HospitalSubscription.objects.select_related('plan')
            .filter(hospital=hospital)
            .order_by('-created_at')
            .first()
        )
        signed = _issue_signed_license_token(hospital, sub)

        from apps.authentication.models import HospitalMembership, MembershipStatus
        from apps.clinical.models import Bed

        usage = {
            'branches_used': hospital.branches.filter(is_active=True).count(),
            'users_used': HospitalMembership.objects.filter(
                hospital=hospital, membership_status=MembershipStatus.ACTIVE
            ).count(),
            'beds_used': Bed.objects.filter(hospital=hospital).count(),
        }

        return Response(
            {
                'hospital_id': str(hospital.id),
                'hospital_name': hospital.name,
                'hospital_code': hospital.code,
                'usage': usage,
                **signed,
            },
            status=status.HTTP_200_OK,
        )


class LicenseVerifyView(APIView):
    """Verifies a short-lived signed Merugu License JWT server-side."""
    permission_classes = [IsAuthenticated]

    def post(self, request):
        token = (request.data.get('license_token') or '').strip()
        if not token:
            return Response({'valid': False, 'error': 'license_token is required.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            claims = jwt.decode(token, settings.SECRET_KEY, algorithms=['HS256'])
            return Response({'valid': True, 'claims': claims}, status=status.HTTP_200_OK)
        except jwt.ExpiredSignatureError:
            return Response({'valid': False, 'error': 'License token has expired.'}, status=status.HTTP_401_UNAUTHORIZED)
        except jwt.InvalidTokenError:
            return Response({'valid': False, 'error': 'Invalid license token signature.'}, status=status.HTTP_401_UNAUTHORIZED)


class RazorpaySubscriptionWebhookView(APIView):
    """
    Verified, idempotent server-to-server Razorpay Subscription Webhook.
    Never trusts browser redirects; validates HMAC-SHA256 X-Razorpay-Signature,
    deduplicates by payment/event reference, activates/renews subscription, and audits.
    """
    permission_classes = [AllowAny]
    authentication_classes = []

    @transaction.atomic
    def post(self, request):
        raw_body = request.body or b''
        signature = (request.headers.get('X-Razorpay-Signature') or '').strip()
        secret = getattr(settings, 'RAZORPAY_WEBHOOK_SECRET', '') or ''

        expected_sig = hmac.new(secret.encode('utf-8'), raw_body, hashlib.sha256).hexdigest()
        if not signature or not secret or not hmac.compare_digest(signature, expected_sig):
            return Response(
                {'error': 'Invalid or missing Razorpay webhook signature.'},
                status=status.HTTP_401_UNAUTHORIZED,
            )

        try:
            payload = json.loads(raw_body.decode('utf-8')) if raw_body else {}
        except ValueError:
            return Response({'error': 'Malformed JSON payload.'}, status=status.HTTP_400_BAD_REQUEST)

        event = payload.get('event') or ''
        notes = (
            payload.get('payload', {}).get('payment', {}).get('entity', {}).get('notes')
            or payload.get('payload', {}).get('subscription', {}).get('entity', {}).get('notes')
            or payload.get('notes')
            or {}
        )
        payment_entity = payload.get('payload', {}).get('payment', {}).get('entity', {})
        txn_ref = (payment_entity.get('id') or payload.get('event_id') or '').strip()
        hospital_id = notes.get('hospital_id')
        plan_code = notes.get('plan_code')

        if not hospital_id:
            return Response({'status': 'ignored', 'reason': 'Missing hospital_id in webhook notes.'}, status=status.HTTP_200_OK)

        hospital = Hospital.objects.filter(id=hospital_id).first()
        if not hospital:
            return Response({'error': 'Target hospital not found.'}, status=status.HTTP_404_NOT_FOUND)

        # Idempotency guard: never process the same verified payment transaction twice
        if txn_ref and SubscriptionPaymentRecord.objects.filter(transaction_reference=txn_ref).exists():
            return Response(
                {'status': 'already_processed', 'transaction_reference': txn_ref},
                status=status.HTTP_200_OK,
            )

        sub = HospitalSubscription.objects.select_related('plan').filter(hospital=hospital).order_by('-created_at').first()
        if not sub and plan_code:
            plan = SubscriptionPlan.objects.filter(code=plan_code).first()
            if plan:
                sub = HospitalSubscription.objects.create(
                    hospital=hospital,
                    plan=plan,
                    status=SubscriptionStatus.ACTIVE,
                    billing_cycle=plan.billing_cycle,
                    start_date=timezone.localdate(),
                    expiry_date=timezone.localdate() + timedelta(days=30),
                )

        if not sub:
            return Response({'error': 'No subscription found or creatable for hospital.'}, status=status.HTTP_400_BAD_REQUEST)

        today = timezone.localdate()
        amount_paise = payment_entity.get('amount')
        amount_inr = (Decimal(str(amount_paise)) / Decimal('100')) if amount_paise is not None else sub.effective_price

        if event in ('subscription.charged', 'payment.captured', 'invoice.paid'):
            days = 365 if sub.billing_cycle == BillingCycle.ANNUAL else (90 if sub.billing_cycle == BillingCycle.QUARTERLY else 30)
            base_date = max(today, sub.expiry_date) if sub.expiry_date else today
            sub.expiry_date = base_date + timedelta(days=days)
            sub.status = SubscriptionStatus.ACTIVE
            sub.save(update_fields=['expiry_date', 'status', 'updated_at'])

            if hospital.status != HospitalStatus.ACTIVE or not hospital.is_active:
                hospital.status = HospitalStatus.ACTIVE
                hospital.is_active = True
                hospital.save(update_fields=['status', 'is_active'])

            payment_rec = SubscriptionPaymentRecord.objects.create(
                subscription=sub,
                hospital=hospital,
                invoice_reference=f"SAAS-INV-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}",
                amount=amount_inr,
                currency=payment_entity.get('currency', 'INR'),
                payment_status='PAID',
                payment_mode='RAZORPAY_WEBHOOK',
                billing_period_start=today,
                billing_period_end=sub.expiry_date,
                paid_at=timezone.now(),
                transaction_reference=txn_ref or f"RZP-{uuid.uuid4().hex[:8].upper()}",
                notes=f"Auto-verified via Razorpay webhook event '{event}'.",
            )
            PlatformAuditLog.objects.create(
                actor_email='razorpay-webhook@merugu.saas',
                action='SUBSCRIPTION_RENEWED_WEBHOOK',
                target_hospital=hospital,
                entity_type='HospitalSubscription',
                entity_id=str(sub.id),
                details={'event': event, 'transaction_reference': payment_rec.transaction_reference, 'amount': str(amount_inr)},
            )
            return Response(
                {
                    'status': 'activated',
                    'hospital_code': hospital.code,
                    'expiry_date': sub.expiry_date.isoformat(),
                    'invoice_reference': payment_rec.invoice_reference,
                },
                status=status.HTTP_200_OK,
            )

        if event in ('payment.failed', 'subscription.halted'):
            sub.status = SubscriptionStatus.PAST_DUE
            sub.save(update_fields=['status', 'updated_at'])
            SubscriptionPaymentRecord.objects.create(
                subscription=sub,
                hospital=hospital,
                invoice_reference=f"SAAS-FAIL-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}",
                amount=amount_inr,
                currency=payment_entity.get('currency', 'INR'),
                payment_status='FAILED',
                payment_mode='RAZORPAY_WEBHOOK',
                billing_period_start=today,
                billing_period_end=sub.expiry_date,
                transaction_reference=txn_ref or f"RZP-FAIL-{uuid.uuid4().hex[:8].upper()}",
                notes=f"Payment failure received via Razorpay webhook '{event}'.",
            )
            PlatformAuditLog.objects.create(
                actor_email='razorpay-webhook@merugu.saas',
                action='SUBSCRIPTION_PAYMENT_FAILED',
                target_hospital=hospital,
                entity_type='HospitalSubscription',
                entity_id=str(sub.id),
                details={'event': event, 'transaction_reference': txn_ref},
            )
            return Response({'status': 'marked_past_due'}, status=status.HTTP_200_OK)

        return Response({'status': 'ignored', 'event': event}, status=status.HTTP_200_OK)
