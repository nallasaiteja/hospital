"""
Receptionist Front-Desk Billing, Collections Ledger, Patient Bill Lookup & EOD Handover APIs.

Strictly hospital-scoped (fail-closed tenant isolation):
- Shows all pending hospital bills (OPD, IPD, Emergency, Lab, Pharmacy, General)
- Shows previous days / months / years collections with Collector Name & Role
- Lookup any patient by Phone Number, Aadhaar Number, MRN, or Name to see Pending vs Cleared bills
  separately with Date / Month / Year filters
- Collect payment directly against any pending hospital bill (updates Invoice, Payment, PaymentReceipt)
- End-of-Day (EOD) Handover Log where Receptionist records total collected amount & their name at day-end
  so next-day receptionists and management can inspect daily closings & system variance.
"""

import datetime
import re
import uuid
from decimal import Decimal, InvalidOperation

from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import status
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authentication.models import PatientProfile, RoleEnum, StaffProfile
from apps.authentication.permissions import resolve_user_profile
from apps.billing_finance.models import (
    ChargeItemType,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    Payment,
    PaymentMethod,
    PaymentReceipt,
    ReceptionEODHandover,
)
from apps.core.activity_log_service import ActivityLogService


ALLOWED_BILLING_DESK_ROLES = {
    RoleEnum.RECEPTIONIST,
    RoleEnum.BILLING_EXECUTIVE,
    RoleEnum.CASHIER,
    RoleEnum.HOSPITAL_ADMIN,
    RoleEnum.BRANCH_MANAGER,
    RoleEnum.FINANCE_MANAGER,
    RoleEnum.ACCOUNTANT,
    RoleEnum.AUDITOR,
    RoleEnum.SUPER_ADMIN,
    RoleEnum.PLATFORM_SUPER_ADMIN,
}

COLLECT_ALLOWED_ROLES = {
    RoleEnum.RECEPTIONIST,
    RoleEnum.BILLING_EXECUTIVE,
    RoleEnum.CASHIER,
    RoleEnum.FINANCE_MANAGER,
    RoleEnum.ACCOUNTANT,
    RoleEnum.SUPER_ADMIN,
    RoleEnum.PLATFORM_SUPER_ADMIN,
}


def _resolve_context(request):
    prof = resolve_user_profile(request)
    active_m = getattr(request, 'active_membership', None)
    role_name = (
        active_m.role.name
        if (active_m and active_m.role)
        else (prof.role.name if (prof and prof.role) else None)
    )
    is_super = bool(
        getattr(request.user, 'is_superuser', False)
        or getattr(request, 'is_platform_super_admin', False)
        or role_name in (RoleEnum.SUPER_ADMIN, RoleEnum.PLATFORM_SUPER_ADMIN)
    )
    hospital_id = None
    branch = None
    if active_m and active_m.hospital_id:
        hospital_id = active_m.hospital_id
        branch = getattr(active_m, 'branch', None) or (
            prof.staff_profile.branch if (prof and hasattr(prof, 'staff_profile') and prof.staff_profile) else None
        )
    elif prof and hasattr(prof, 'staff_profile') and prof.staff_profile:
        hospital_id = prof.staff_profile.hospital_id or (
            prof.staff_profile.branch.hospital_id if prof.staff_profile.branch else None
        )
        branch = prof.staff_profile.branch
    else:
        hospital_id = getattr(request, 'active_hospital_id', None)
    return prof, role_name, hospital_id, branch, is_super


def _scope_by_hospital(qs, hospital_id, is_super, branch_field='branch'):
    if is_super and not hospital_id:
        return qs
    if not hospital_id:
        return qs.none()
    return qs.filter(Q(hospital_id=hospital_id) | Q(**{f'{branch_field}__hospital_id': hospital_id}))


def _serialize_invoice(inv: Invoice):
    up = inv.patient.user_profile
    payments_data = []
    for p in inv.payments.all():
        collector_name = p.received_by.user_profile.full_name if p.received_by and p.received_by.user_profile else 'Hospital Desk'
        collector_role = (
            p.received_by.user_profile.role.display_name
            if (p.received_by and p.received_by.user_profile and p.received_by.user_profile.role)
            else ''
        )
        payments_data.append({
            'id': str(p.id),
            'payment_number': p.payment_number,
            'amount': str(p.amount),
            'payment_method': p.payment_method,
            'transaction_reference': p.transaction_reference or '',
            'collected_by_name': collector_name,
            'collected_by_role': collector_role,
            'payment_date': p.payment_date.isoformat() if p.payment_date else None,
        })

    last_collector = payments_data[0]['collected_by_name'] if payments_data else ''

    return {
        'id': str(inv.id),
        'invoice_number': inv.invoice_number,
        'encounter_type': inv.encounter_type,
        'invoice_date': inv.invoice_date.isoformat() if inv.invoice_date else None,
        'due_date': inv.due_date.isoformat() if inv.due_date else None,
        'status': inv.status,
        'total_amount': str(inv.total_amount),
        'paid_amount': str(inv.paid_amount),
        'balance_amount': str(inv.balance_amount),
        'branch_name': inv.branch.name if inv.branch else '',
        'patient_id': str(inv.patient_id),
        'patient_name': up.full_name if up else '',
        'patient_mrn': inv.patient.medical_record_number,
        'patient_phone': up.phone_number if up else '',
        'patient_aadhaar': inv.patient.aadhaar_number or '',
        'collected_by_name': last_collector,
        'payments': payments_data,
        'items': [
            {
                'description': item.description,
                'item_type': item.item_type,
                'quantity': item.quantity,
                'unit_price': str(item.unit_price),
                'subtotal': str(item.subtotal),
            }
            for item in inv.items.all()
        ],
    }


def _serialize_payment(p: Payment):
    up = p.patient.user_profile
    collector_name = p.received_by.user_profile.full_name if p.received_by and p.received_by.user_profile else 'Hospital Desk'
    collector_role = (
        p.received_by.user_profile.role.display_name
        if (p.received_by and p.received_by.user_profile and p.received_by.user_profile.role)
        else ''
    )
    return {
        'id': str(p.id),
        'payment_number': p.payment_number,
        'invoice_id': str(p.invoice_id),
        'invoice_number': p.invoice.invoice_number if p.invoice else '',
        'encounter_type': p.invoice.encounter_type if p.invoice else 'GENERAL',
        'invoice_status': p.invoice.status if p.invoice else '',
        'patient_id': str(p.patient_id),
        'patient_name': up.full_name if up else '',
        'patient_mrn': p.patient.medical_record_number,
        'patient_phone': up.phone_number if up else '',
        'amount': str(p.amount),
        'payment_method': p.payment_method,
        'transaction_reference': p.transaction_reference or '',
        'collected_by_name': collector_name,
        'collected_by_role': collector_role,
        'payment_date': p.payment_date.isoformat() if p.payment_date else None,
        'branch_name': p.branch.name if p.branch else '',
    }


def _serialize_eod(e: ReceptionEODHandover):
    return {
        'id': str(e.id),
        'handover_date': e.handover_date.isoformat() if e.handover_date else None,
        'receptionist_name': e.receptionist_name,
        'submitted_by_email': e.submitted_by.email if e.submitted_by else '',
        'shift_label': e.shift_label,
        'entered_total_amount': str(e.entered_total_amount),
        'cash_collected': str(e.cash_collected),
        'online_collected': str(e.online_collected),
        'system_calculated_total': str(e.system_calculated_total),
        'variance_amount': str(e.variance_amount),
        'notes': e.notes or '',
        'branch_name': e.branch.name if e.branch else '',
        'created_at': e.created_at.isoformat() if e.created_at else None,
    }


class ReceptionBillingOverviewView(APIView):
    """
    GET /api/v1/billing-finance/reception-desk/overview/
    Returns:
      - All pending hospital bills (ISSUED, PARTIALLY_PAID, DRAFT with balance > 0)
      - Collections ledger filtered by DATE / MONTH / YEAR / ALL with Collector Name
      - Per-collector breakdown
      - Today's live system collection total (for EOD reconciliation)
      - Recent EOD handover records
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        prof, role_name, hospital_id, _branch, is_super = _resolve_context(request)
        if not prof or role_name not in ALLOWED_BILLING_DESK_ROLES:
            return Response(
                {'error': 'Access denied: Reception / Billing Desk permission required.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        today = timezone.localdate()
        filter_mode = (request.query_params.get('filter_mode') or 'DATE').upper()
        date_str = request.query_params.get('date') or today.isoformat()
        month_str = request.query_params.get('month') or str(today.month)
        year_str = request.query_params.get('year') or str(today.year)
        collector_q = (request.query_params.get('collector') or '').strip()

        # 1. All hospital pending bills (always live across the hospital)
        inv_base = _scope_by_hospital(
            Invoice.objects.select_related('patient__user_profile', 'branch').prefetch_related(
                'items', 'payments__received_by__user_profile__role'
            ),
            hospital_id,
            is_super,
        )
        pending_qs = inv_base.filter(
            status__in=[InvoiceStatus.ISSUED, InvoiceStatus.PARTIALLY_PAID, InvoiceStatus.PENDING_APPROVAL],
            balance_amount__gt=Decimal('0.00'),
        ).order_by('-invoice_date', '-created_at')

        pending_list = list(pending_qs[:150])
        total_pending_amount = sum((i.balance_amount for i in pending_list), Decimal('0.00'))

        # 2. Hospital payments filtered by Date / Month / Year / All
        pay_base = _scope_by_hospital(
            Payment.objects.select_related(
                'invoice', 'patient__user_profile', 'branch', 'received_by__user_profile__role'
            ),
            hospital_id,
            is_super,
        )

        # Today's live system total for EOD reconciliation
        today_pay_qs = pay_base.filter(payment_date__date=today)
        today_system_total = today_pay_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        today_cash_total = today_pay_qs.filter(payment_method=PaymentMethod.CASH).aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        today_online_total = today_system_total - today_cash_total

        period_pay_qs = pay_base
        if filter_mode == 'DATE':
            try:
                target_date = datetime.date.fromisoformat(date_str)
                period_pay_qs = period_pay_qs.filter(payment_date__date=target_date)
            except ValueError:
                period_pay_qs = period_pay_qs.filter(payment_date__date=today)
        elif filter_mode == 'MONTH':
            try:
                m_int = int(month_str)
                y_int = int(year_str)
                period_pay_qs = period_pay_qs.filter(payment_date__year=y_int, payment_date__month=m_int)
            except ValueError:
                period_pay_qs = period_pay_qs.filter(payment_date__year=today.year, payment_date__month=today.month)
        elif filter_mode == 'YEAR':
            try:
                y_int = int(year_str)
                period_pay_qs = period_pay_qs.filter(payment_date__year=y_int)
            except ValueError:
                period_pay_qs = period_pay_qs.filter(payment_date__year=today.year)

        if collector_q:
            period_pay_qs = period_pay_qs.filter(
                Q(received_by__user_profile__first_name__icontains=collector_q)
                | Q(received_by__user_profile__last_name__icontains=collector_q)
            )

        period_payments = list(period_pay_qs.order_by('-payment_date')[:250])
        period_total_collected = sum((p.amount for p in period_payments), Decimal('0.00'))
        period_cash = sum((p.amount for p in period_payments if p.payment_method == PaymentMethod.CASH), Decimal('0.00'))
        period_online = period_total_collected - period_cash

        # 3. Collector breakdown for the selected period
        collector_map = {}
        for p in period_payments:
            cname = p.received_by.user_profile.full_name if (p.received_by and p.received_by.user_profile) else 'Hospital Desk'
            crole = (
                p.received_by.user_profile.role.display_name
                if (p.received_by and p.received_by.user_profile and p.received_by.user_profile.role)
                else 'Staff'
            )
            entry = collector_map.setdefault(
                cname,
                {
                    'collector_name': cname,
                    'collector_role': crole,
                    'payment_count': 0,
                    'total_collected': Decimal('0.00'),
                    'cash_total': Decimal('0.00'),
                    'online_total': Decimal('0.00'),
                },
            )
            entry['payment_count'] += 1
            entry['total_collected'] += p.amount
            if p.payment_method == PaymentMethod.CASH:
                entry['cash_total'] += p.amount
            else:
                entry['online_total'] += p.amount

        collector_breakdown = [
            {
                'collector_name': v['collector_name'],
                'collector_role': v['collector_role'],
                'payment_count': v['payment_count'],
                'total_collected': str(v['total_collected']),
                'cash_total': str(v['cash_total']),
                'online_total': str(v['online_total']),
            }
            for v in sorted(collector_map.values(), key=lambda x: x['total_collected'], reverse=True)
        ]

        # 4. EOD Handovers (recent 60 entries for the hospital)
        eod_qs = _scope_by_hospital(
            ReceptionEODHandover.objects.select_related('branch', 'submitted_by'),
            hospital_id,
            is_super,
        ).order_by('-handover_date', '-created_at')[:60]

        return Response(
            {
                'summary': {
                    'pending_bills_count': len(pending_list),
                    'pending_bills_total': str(total_pending_amount),
                    'period_collected_total': str(period_total_collected),
                    'period_cash_total': str(period_cash),
                    'period_online_total': str(period_online),
                    'period_payments_count': len(period_payments),
                    'today_system_total': str(today_system_total),
                    'today_cash_total': str(today_cash_total),
                    'today_online_total': str(today_online_total),
                    'today_date': today.isoformat(),
                },
                'pending_bills': [_serialize_invoice(i) for i in pending_list],
                'period_collections': [_serialize_payment(p) for p in period_payments],
                'collector_breakdown': collector_breakdown,
                'eod_handovers': [_serialize_eod(e) for e in eod_qs],
            },
            status=status.HTTP_200_OK,
        )


class ReceptionPatientBillLookupView(APIView):
    """
    GET /api/v1/billing-finance/reception-desk/patient-lookup/?q=<phone|aadhaar|mrn|name>&filter_mode=ALL|DATE|MONTH|YEAR&date=&month=&year=
    Looks up patient(s) in the active hospital by phone number, Aadhaar number, MRN, or name,
    and returns their Pending Bills and Cleared Bills separately with date/month/year filtering.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        prof, role_name, hospital_id, _branch, is_super = _resolve_context(request)
        if not prof or role_name not in ALLOWED_BILLING_DESK_ROLES:
            return Response(
                {'error': 'Access denied: Reception / Billing Desk permission required.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        q = (request.query_params.get('q') or '').strip()
        patient_id = (request.query_params.get('patient_id') or '').strip()
        filter_mode = (request.query_params.get('filter_mode') or 'ALL').upper()
        date_str = request.query_params.get('date') or ''
        month_str = request.query_params.get('month') or ''
        year_str = request.query_params.get('year') or ''

        if not q and not patient_id:
            return Response(
                {'error': 'Enter a patient phone number, Aadhaar number, MRN, or name to search.'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        pat_qs = PatientProfile.objects.select_related('user_profile', 'primary_branch')
        if not is_super or hospital_id:
            if not hospital_id:
                pat_qs = pat_qs.none()
            else:
                pat_qs = pat_qs.filter(
                    Q(hospital_id=hospital_id) | Q(primary_branch__hospital_id=hospital_id)
                )

        if patient_id:
            matched_patients = list(pat_qs.filter(id=patient_id)[:1])
        else:
            digits = re.sub(r'\D', '', q)
            search_q = (
                Q(medical_record_number__icontains=q)
                | Q(user_profile__phone_number__icontains=q)
                | Q(aadhaar_number__icontains=q)
                | Q(govt_id_number__icontains=q)
                | Q(user_profile__first_name__icontains=q)
                | Q(user_profile__last_name__icontains=q)
                | Q(user_profile__email__icontains=q)
            )
            if len(digits) >= 6:
                search_q |= Q(user_profile__phone_number__icontains=digits[-10:]) | Q(aadhaar_number__icontains=digits)
            matched_patients = list(pat_qs.filter(search_q).order_by('-created_at')[:15])

        if not matched_patients:
            return Response(
                {
                    'matches': [],
                    'selected_patient': None,
                    'pending_bills': [],
                    'cleared_bills': [],
                    'totals': {
                        'total_billed': '0.00',
                        'total_cleared': '0.00',
                        'total_pending': '0.00',
                        'pending_count': 0,
                        'cleared_count': 0,
                    },
                },
                status=status.HTTP_200_OK,
            )

        selected = matched_patients[0]
        inv_qs = Invoice.objects.select_related('patient__user_profile', 'branch').prefetch_related(
            'items', 'payments__received_by__user_profile__role'
        ).filter(patient=selected).exclude(status=InvoiceStatus.CANCELLED)

        if filter_mode == 'DATE' and date_str:
            try:
                inv_qs = inv_qs.filter(invoice_date=datetime.date.fromisoformat(date_str))
            except ValueError:
                pass
        elif filter_mode == 'MONTH' and month_str and year_str:
            try:
                inv_qs = inv_qs.filter(invoice_date__year=int(year_str), invoice_date__month=int(month_str))
            except ValueError:
                pass
        elif filter_mode == 'YEAR' and year_str:
            try:
                inv_qs = inv_qs.filter(invoice_date__year=int(year_str))
            except ValueError:
                pass

        all_invs = list(inv_qs.order_by('-invoice_date', '-created_at'))
        pending = [i for i in all_invs if i.balance_amount > Decimal('0.00') and i.status != InvoiceStatus.PAID]
        cleared = [i for i in all_invs if i.status == InvoiceStatus.PAID or i.balance_amount <= Decimal('0.00')]

        total_billed = sum((i.total_amount for i in all_invs), Decimal('0.00'))
        total_cleared = sum((i.paid_amount for i in all_invs), Decimal('0.00'))
        total_pending = sum((i.balance_amount for i in pending), Decimal('0.00'))

        return Response(
            {
                'matches': [
                    {
                        'id': str(p.id),
                        'full_name': p.user_profile.full_name,
                        'medical_record_number': p.medical_record_number,
                        'phone_number': p.user_profile.phone_number or '',
                        'aadhaar_number': p.aadhaar_number or '',
                        'email': p.user_profile.email or '',
                    }
                    for p in matched_patients
                ],
                'selected_patient': {
                    'id': str(selected.id),
                    'full_name': selected.user_profile.full_name,
                    'medical_record_number': selected.medical_record_number,
                    'phone_number': selected.user_profile.phone_number or '',
                    'aadhaar_number': selected.aadhaar_number or '',
                    'email': selected.user_profile.email or '',
                    'blood_group': selected.blood_group or '',
                },
                'pending_bills': [_serialize_invoice(i) for i in pending],
                'cleared_bills': [_serialize_invoice(i) for i in cleared],
                'totals': {
                    'total_billed': str(total_billed),
                    'total_cleared': str(total_cleared),
                    'total_pending': str(total_pending),
                    'pending_count': len(pending),
                    'cleared_count': len(cleared),
                },
            },
            status=status.HTTP_200_OK,
        )


class ReceptionCollectPaymentView(APIView):
    """
    POST /api/v1/billing-finance/reception-desk/collect-payment/
    Collects full or partial payment on a pending hospital invoice and updates
    Invoice, Payment, and PaymentReceipt atomically.
    """
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        prof, role_name, hospital_id, branch, is_super = _resolve_context(request)
        if not prof or role_name not in COLLECT_ALLOWED_ROLES:
            return Response(
                {'error': 'Access denied: Only authorized Reception / Billing staff can collect payments.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        invoice_id = request.data.get('invoice_id')
        amount_raw = request.data.get('amount')
        method = (request.data.get('payment_method') or PaymentMethod.CASH).upper().strip()
        ref = (request.data.get('transaction_reference') or '').strip()

        if not invoice_id:
            return Response({'error': 'invoice_id is required.'}, status=status.HTTP_400_BAD_REQUEST)
        try:
            amount = Decimal(str(amount_raw))
            if amount <= Decimal('0.00'):
                raise InvalidOperation()
        except Exception:
            return Response({'error': 'Enter a valid payment amount greater than 0.'}, status=status.HTTP_400_BAD_REQUEST)

        if method not in PaymentMethod.values:
            method = PaymentMethod.CASH

        inv_qs = _scope_by_hospital(
            Invoice.objects.select_related('patient__user_profile', 'branch'),
            hospital_id,
            is_super,
        )
        inv = inv_qs.select_for_update().filter(id=invoice_id).first()
        if not inv:
            return Response({'error': 'Invoice not found in your hospital.'}, status=status.HTTP_404_NOT_FOUND)
        if inv.balance_amount <= Decimal('0.00') or inv.status == InvoiceStatus.PAID:
            return Response({'error': 'This invoice is already fully paid.'}, status=status.HTTP_400_BAD_REQUEST)
        if amount > inv.balance_amount:
            return Response(
                {'error': f'Payment amount (₹{amount}) exceeds pending balance (₹{inv.balance_amount}).'},
                status=status.HTTP_400_BAD_REQUEST,
            )

        staff_prof = getattr(prof, 'staff_profile', None)
        if not staff_prof:
            staff_prof = StaffProfile.objects.filter(hospital_id=hospital_id).first()
        if not staff_prof:
            return Response({'error': 'Staff profile is required to record payment.'}, status=status.HTTP_400_BAD_REQUEST)

        now = timezone.now()
        pay_num = f"PAY-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        rec_num = f"RCP-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"

        payment = Payment.objects.create(
            hospital_id=inv.hospital_id or hospital_id,
            payment_number=pay_num,
            invoice=inv,
            patient=inv.patient,
            branch=inv.branch,
            amount=amount,
            payment_method=method,
            transaction_reference=ref,
            received_by=staff_prof,
            payment_date=now,
        )

        inv.paid_amount = (inv.paid_amount or Decimal('0.00')) + amount
        inv.recalculate_totals()

        receipt = PaymentReceipt.objects.create(
            hospital_id=inv.hospital_id or hospital_id,
            receipt_number=rec_num,
            invoice=inv,
            payment=payment,
            patient=inv.patient,
            amount_paid=amount,
            balance_after_payment=inv.balance_amount,
            cashier=staff_prof,
            payment_method=method,
            payment_date=now,
        )

        ActivityLogService.record(
            action='RECEPTION_PAYMENT_COLLECTED',
            entity_type='Invoice',
            entity_id=str(inv.id),
            module='BILLING',
            request=request,
            user_profile=prof,
            branch=inv.branch,
            new_values={
                'invoice_number': inv.invoice_number,
                'payment_number': pay_num,
                'receipt_number': rec_num,
                'amount': str(amount),
                'payment_method': method,
                'collected_by': prof.full_name,
                'new_status': inv.status,
            },
            description=f"Collected ₹{amount} ({method}) for {inv.invoice_number} by {prof.full_name}.",
        )

        return Response(
            {
                'message': f"Payment of ₹{amount} collected successfully. Receipt: {rec_num}",
                'receipt_number': receipt.receipt_number,
                'payment': _serialize_payment(payment),
                'invoice': _serialize_invoice(inv),
            },
            status=status.HTTP_201_CREATED,
        )


class ReceptionEODHandoverView(APIView):
    """
    GET / POST /api/v1/billing-finance/reception-desk/eod-handover/
    Allows Receptionist to log daily End-of-Day total collected amount & their name,
    and lets tomorrow's receptionist / management inspect previous days' EOD handovers.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request):
        prof, role_name, hospital_id, _branch, is_super = _resolve_context(request)
        if not prof or role_name not in ALLOWED_BILLING_DESK_ROLES:
            return Response(
                {'error': 'Access denied: Reception / Billing Desk permission required.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        qs = _scope_by_hospital(
            ReceptionEODHandover.objects.select_related('branch', 'submitted_by'),
            hospital_id,
            is_super,
        )
        date_str = request.query_params.get('date')
        month_str = request.query_params.get('month')
        year_str = request.query_params.get('year')

        if date_str:
            try:
                qs = qs.filter(handover_date=datetime.date.fromisoformat(date_str))
            except ValueError:
                pass
        elif month_str and year_str:
            try:
                qs = qs.filter(handover_date__year=int(year_str), handover_date__month=int(month_str))
            except ValueError:
                pass
        elif year_str:
            try:
                qs = qs.filter(handover_date__year=int(year_str))
            except ValueError:
                pass

        return Response([_serialize_eod(e) for e in qs.order_by('-handover_date', '-created_at')[:100]], status=status.HTTP_200_OK)

    @transaction.atomic
    def post(self, request):
        prof, role_name, hospital_id, branch, is_super = _resolve_context(request)
        if not prof or role_name not in COLLECT_ALLOWED_ROLES:
            return Response(
                {'error': 'Access denied: Only Reception / Billing staff can submit EOD handovers.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        receptionist_name = (request.data.get('receptionist_name') or '').strip()
        handover_date_str = (request.data.get('handover_date') or timezone.localdate().isoformat()).strip()
        shift_label = (request.data.get('shift_label') or 'Full Day').strip()
        notes = (request.data.get('notes') or '').strip()

        if not receptionist_name:
            return Response({'error': 'Receptionist Name is required for EOD handover.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            handover_date = datetime.date.fromisoformat(handover_date_str)
        except ValueError:
            return Response({'error': 'Invalid handover_date format (YYYY-MM-DD).'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            entered_total = Decimal(str(request.data.get('entered_total_amount', '0')))
            cash_val = Decimal(str(request.data.get('cash_collected') or '0'))
            online_val = Decimal(str(request.data.get('online_collected') or '0'))
            if entered_total < Decimal('0.00'):
                raise InvalidOperation()
        except Exception:
            return Response({'error': 'Please enter a valid numeric total collected amount.'}, status=status.HTTP_400_BAD_REQUEST)

        # Compute authoritative system total for that date in this hospital
        pay_qs = _scope_by_hospital(Payment.objects.all(), hospital_id, is_super).filter(
            payment_date__date=handover_date
        )
        system_total = pay_qs.aggregate(total=Sum('amount'))['total'] or Decimal('0.00')
        variance = entered_total - system_total

        eod = ReceptionEODHandover.objects.create(
            hospital_id=hospital_id,
            branch=branch,
            handover_date=handover_date,
            receptionist_name=receptionist_name,
            submitted_by=prof,
            shift_label=shift_label,
            entered_total_amount=entered_total,
            cash_collected=cash_val,
            online_collected=online_val,
            system_calculated_total=system_total,
            variance_amount=variance,
            notes=notes,
        )

        ActivityLogService.record(
            action='RECEPTION_EOD_HANDOVER_SUBMITTED',
            entity_type='ReceptionEODHandover',
            entity_id=str(eod.id),
            module='BILLING',
            request=request,
            user_profile=prof,
            branch=branch,
            new_values={
                'handover_date': handover_date.isoformat(),
                'receptionist_name': receptionist_name,
                'entered_total_amount': str(entered_total),
                'system_calculated_total': str(system_total),
                'variance_amount': str(variance),
            },
            description=f"EOD Handover submitted for {handover_date} by {receptionist_name}: Entered ₹{entered_total} (System ₹{system_total}).",
        )

        return Response(_serialize_eod(eod), status=status.HTTP_201_CREATED)


class ReceptionGenerateBillView(APIView):
    """
    POST /api/v1/billing-finance/reception-desk/generate-bill/
    Creates a new hospital Invoice with line items (InvoiceItem) for a patient in the active hospital,
    and optionally collects immediate full or partial payment (creating Payment + PaymentReceipt).
    """
    permission_classes = [IsAuthenticated]

    @transaction.atomic
    def post(self, request):
        prof, role_name, hospital_id, branch, is_super = _resolve_context(request)
        if not prof or role_name not in COLLECT_ALLOWED_ROLES:
            return Response(
                {'error': 'Access denied: Only authorized Reception / Billing staff can generate bills.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        data = request.data
        patient_id = data.get('patient_id')
        encounter_type = (data.get('encounter_type') or 'OPD').upper().strip()
        items = data.get('items') or []
        notes = (data.get('notes') or '').strip()
        collect_now = bool(data.get('collect_now', False))
        payment_method = (data.get('payment_method') or PaymentMethod.CASH).upper().strip()
        transaction_reference = (data.get('transaction_reference') or '').strip()

        if not patient_id:
            return Response({'error': 'Please select a patient.'}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(items, list) or len(items) == 0:
            return Response({'error': 'Add at least one billable item / charge.'}, status=status.HTTP_400_BAD_REQUEST)

        pat_qs = PatientProfile.objects.select_related('user_profile', 'primary_branch')
        if not is_super or hospital_id:
            if not hospital_id:
                return Response({'error': 'Hospital context required.'}, status=status.HTTP_403_FORBIDDEN)
            pat_qs = pat_qs.filter(Q(hospital_id=hospital_id) | Q(primary_branch__hospital_id=hospital_id))
        patient = pat_qs.filter(id=patient_id).first()
        if not patient:
            return Response({'error': 'Selected patient was not found in your hospital.'}, status=status.HTTP_404_NOT_FOUND)

        target_branch = branch or patient.primary_branch
        if not target_branch:
            return Response({'error': 'Hospital branch context is required to generate an invoice.'}, status=status.HTTP_400_BAD_REQUEST)

        try:
            discount_amount = Decimal(str(data.get('discount_amount') or '0'))
            if discount_amount < Decimal('0.00'):
                raise InvalidOperation()
        except Exception:
            return Response({'error': 'Invalid discount amount.'}, status=status.HTTP_400_BAD_REQUEST)

        parsed_items = []
        for idx, it in enumerate(items):
            desc = (it.get('description') or '').strip()
            if not desc:
                return Response({'error': f'Item #{idx + 1} description is required.'}, status=status.HTTP_400_BAD_REQUEST)
            try:
                qty = int(it.get('quantity') or 1)
                unit_price = Decimal(str(it.get('unit_price') or '0'))
                if qty <= 0 or unit_price <= Decimal('0.00'):
                    raise InvalidOperation()
            except Exception:
                return Response(
                    {'error': f'Item #{idx + 1} must have a valid quantity (>0) and unit price (>0).'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            item_type = (it.get('item_type') or ChargeItemType.GENERAL_SERVICE).upper().strip()
            if item_type not in ChargeItemType.values:
                item_type = ChargeItemType.GENERAL_SERVICE
            parsed_items.append((desc, item_type, qty, unit_price))

        today = timezone.localdate()
        inv_num = f"INV-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
        inv = Invoice.objects.create(
            hospital_id=hospital_id or target_branch.hospital_id,
            invoice_number=inv_num,
            patient=patient,
            branch=target_branch,
            encounter_type=encounter_type,
            invoice_date=today,
            discount_amount=discount_amount,
            status=InvoiceStatus.ISSUED,
            notes=notes,
        )

        for desc, item_type, qty, unit_price in parsed_items:
            InvoiceItem.objects.create(
                invoice=inv,
                item_type=item_type,
                description=desc,
                quantity=qty,
                unit_price=unit_price,
                subtotal=unit_price * qty,
            )

        inv.recalculate_totals()

        receipt_number = None
        if collect_now:
            try:
                pay_amt = Decimal(str(data.get('paid_now_amount') or inv.balance_amount))
                if pay_amt <= Decimal('0.00') or pay_amt > inv.balance_amount:
                    raise InvalidOperation()
            except Exception:
                return Response(
                    {'error': f'Immediate payment amount must be between ₹0.01 and ₹{inv.balance_amount}.'},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            if payment_method not in PaymentMethod.values:
                payment_method = PaymentMethod.CASH

            staff_prof = getattr(prof, 'staff_profile', None) or StaffProfile.objects.filter(hospital_id=hospital_id).first()
            if not staff_prof:
                return Response({'error': 'Staff profile is required to record payment.'}, status=status.HTTP_400_BAD_REQUEST)

            now = timezone.now()
            pay_num = f"PAY-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
            rec_num = f"RCP-{now.strftime('%Y%m%d')}-{uuid.uuid4().hex[:6].upper()}"
            payment = Payment.objects.create(
                hospital_id=inv.hospital_id,
                payment_number=pay_num,
                invoice=inv,
                patient=patient,
                branch=target_branch,
                amount=pay_amt,
                payment_method=payment_method,
                transaction_reference=transaction_reference,
                received_by=staff_prof,
                payment_date=now,
            )
            inv.paid_amount = (inv.paid_amount or Decimal('0.00')) + pay_amt
            inv.recalculate_totals()
            receipt = PaymentReceipt.objects.create(
                hospital_id=inv.hospital_id,
                receipt_number=rec_num,
                invoice=inv,
                payment=payment,
                patient=patient,
                amount_paid=pay_amt,
                balance_after_payment=inv.balance_amount,
                cashier=staff_prof,
                payment_method=payment_method,
                payment_date=now,
            )
            receipt_number = receipt.receipt_number

        ActivityLogService.record(
            action='RECEPTION_INVOICE_GENERATED',
            entity_type='Invoice',
            entity_id=str(inv.id),
            module='BILLING',
            request=request,
            user_profile=prof,
            branch=target_branch,
            new_values={
                'invoice_number': inv.invoice_number,
                'total_amount': str(inv.total_amount),
                'paid_amount': str(inv.paid_amount),
                'balance_amount': str(inv.balance_amount),
                'status': inv.status,
            },
            description=f"Invoice {inv.invoice_number} generated for {patient.user_profile.full_name} (₹{inv.total_amount}, status: {inv.status}).",
        )

        return Response(
            {
                'message': (
                    f"Bill {inv.invoice_number} generated & payment collected (Receipt: {receipt_number})."
                    if receipt_number
                    else f"Bill {inv.invoice_number} generated successfully (Pending Balance: ₹{inv.balance_amount})."
                ),
                'receipt_number': receipt_number,
                'invoice': _serialize_invoice(inv),
            },
            status=status.HTTP_201_CREATED,
        )


def _inr_amount_to_words(amount: Decimal) -> str:
    """Converts a numeric INR amount into Indian numbering words (Crores, Lakhs, Thousands)."""
    ones = [
        '', 'ONE', 'TWO', 'THREE', 'FOUR', 'FIVE', 'SIX', 'SEVEN', 'EIGHT', 'NINE',
        'TEN', 'ELEVEN', 'TWELVE', 'THIRTEEN', 'FOURTEEN', 'FIFTEEN', 'SIXTEEN',
        'SEVENTEEN', 'EIGHTEEN', 'NINETEEN',
    ]
    tens = ['', '', 'TWENTY', 'THIRTY', 'FORTY', 'FIFTY', 'SIXTY', 'SEVENTY', 'EIGHTY', 'NINETY']

    def _two(n: int) -> str:
        if n < 20:
            return ones[n]
        return f"{tens[n // 10]} {ones[n % 10]}".strip()

    def _three(n: int) -> str:
        if n < 100:
            return _two(n)
        rem = n % 100
        return f"{ones[n // 100]} HUNDRED" + (f" {_two(rem)}" if rem else '')

    whole = int(max(Decimal('0'), amount))
    if whole == 0:
        return 'ZERO RUPEES ONLY'

    parts = []
    crores = whole // 10000000
    whole %= 10000000
    lakhs = whole // 100000
    whole %= 100000
    thousands = whole // 1000
    whole %= 1000

    if crores:
        parts.append(f"{_two(crores)} CRORE" + ('S' if crores > 1 else ''))
    if lakhs:
        parts.append(f"{_two(lakhs)} LAKH" + ('S' if lakhs > 1 else ''))
    if thousands:
        parts.append(f"{_two(thousands)} THOUSAND")
    if whole:
        parts.append(_three(whole))

    return f"{' '.join(parts)} RUPEES ONLY"


class IPDFinalBillPacketView(APIView):
    """
    GET /api/v1/billing-finance/reception-desk/final-bill-packet/<uuid:invoice_id>/
    Returns the complete structured 4-Page Indian Hospital Final Bill & Settlement Packet:
      - Page 1: Consolidated In-Patient Final Bill (Category-wise summary + Hospital PAN/GSTIN/Logo + Amount in Words)
      - Page 2: Ward Medicines (Date-wise itemized breakup)
      - Page 3: O.T. Medicines & Consumables (Itemized breakup)
      - Page 4: Official Payment Receipt (Cashier receipt with amount in words & signatures)
    Accessible to Receptionist, Billing Executive, Cashier, Insurance Coordinator, Management, and own Patient.
    """
    permission_classes = [IsAuthenticated]

    def get(self, request, invoice_id):
        prof, role_name, hospital_id, _branch, is_super = _resolve_context(request)
        allowed = ALLOWED_BILLING_DESK_ROLES | {RoleEnum.INSURANCE_COORDINATOR, RoleEnum.PATIENT}
        if not prof or role_name not in allowed:
            return Response(
                {'error': 'Access denied: Authorized Billing, Reception, Insurance, or Patient access required.'},
                status=status.HTTP_403_FORBIDDEN,
            )

        inv_qs = Invoice.objects.select_related(
            'hospital',
            'branch',
            'branch__hospital',
            'patient__user_profile',
            'admission__admitting_doctor__user_profile',
            'admission__bed__ward',
            'appointment__doctor__user_profile',
        ).prefetch_related(
            'items',
            'payments__received_by__user_profile',
            'issued_receipts__cashier__user_profile',
        )

        if role_name == RoleEnum.PATIENT:
            inv = inv_qs.filter(id=invoice_id, patient__user_profile=prof).first()
        else:
            inv = _scope_by_hospital(inv_qs, hospital_id, is_super).filter(id=invoice_id).first()

        if not inv:
            return Response({'error': 'Invoice not found in your authorized scope.'}, status=status.HTTP_404_NOT_FOUND)

        hosp = inv.hospital or (inv.branch.hospital if inv.branch else None)
        branch = inv.branch
        pat = inv.patient
        up = pat.user_profile
        adm = inv.admission
        appt = inv.appointment

        # Calculate patient age
        age_str = ''
        if pat.date_of_birth:
            today = timezone.localdate()
            years = today.year - pat.date_of_birth.year - (
                (today.month, today.day) < (pat.date_of_birth.month, pat.date_of_birth.day)
            )
            age_str = f"{max(0, years)} Yrs"

        # Resolve consultant doctor
        consultant = None
        if adm and adm.admitting_doctor:
            consultant = adm.admitting_doctor
        elif appt and appt.doctor:
            consultant = appt.doctor

        consultant_name = (
            f"Dr. {consultant.user_profile.full_name.replace('Dr. ', '').replace('Dr.', '').strip()}"
            if consultant and consultant.user_profile
            else 'Attending Hospital Consultant'
        )
        consultant_spec = (consultant.specialization or consultant.designation) if consultant else ''
        consultant_reg = (consultant.medical_license_number or '') if consultant else ''

        # Check if patient has an OT surgery booking around this admission/invoice
        doop_str = ''
        try:
            from apps.operations_hr.models import OperationTheatreBooking
            ot_b = OperationTheatreBooking.objects.filter(patient=pat).order_by('-scheduled_date').first()
            if ot_b and ot_b.scheduled_date:
                t_str = ot_b.start_time.strftime('%I:%M %p') if ot_b.start_time else ''
                doop_str = f"{ot_b.scheduled_date.strftime('%d/%m/%Y')} {t_str}".strip()
        except Exception:
            pass

        doa_str = (
            timezone.localtime(adm.admission_date).strftime('%d/%m/%Y at %I:%M %p')
            if (adm and adm.admission_date)
            else (inv.invoice_date.strftime('%d/%m/%Y') if inv.invoice_date else '')
        )
        dod_str = (
            timezone.localtime(adm.actual_discharge_date).strftime('%d/%m/%Y at %I:%M %p')
            if (adm and getattr(adm, 'actual_discharge_date', None))
            else (
                adm.expected_discharge_date.strftime('%d/%m/%Y')
                if (adm and getattr(adm, 'expected_discharge_date', None))
                else ''
            )
        )

        # Categorize InvoiceItems into Page 1 Summary + Page 2 Ward Medicines + Page 3 OT Medicines
        ward_meds = []
        ot_meds = []
        category_groups = {}
        category_labels = {
            'SURGERY': 'O.T. & Surgeon Procedure Charges',
            'BED_CHARGE': 'Room & Bed Rent Charges',
            'ICU_CARE': 'ICU / Critical Care Charges',
            'CONSULTATION': 'Consultant & Registration Charges',
            'NURSING': 'Nursing & D.M.O. Charges',
            'LAB_TEST': 'Laboratory & Pathology Charges',
            'RADIOLOGY': 'Radiology & Imaging Charges',
            'EMERGENCY': 'Emergency & Casualty Charges',
            'GENERAL_SERVICE': 'Hospital Services & Misc. Charges',
        }

        for item in inv.items.all():
            desc_lower = (item.description or '').lower()
            item_date = (
                timezone.localtime(item.created_at).strftime('%d/%m/%Y')
                if getattr(item, 'created_at', None)
                else (inv.invoice_date.strftime('%d/%m/%Y') if inv.invoice_date else '')
            )
            if item.item_type == ChargeItemType.PHARMACY or 'medicine' in desc_lower or 'inj:' in desc_lower or 'syring' in desc_lower or 'consumab' in desc_lower:
                row = {
                    'date': item_date,
                    'name': item.description,
                    'unit': '',
                    'quantity': item.quantity,
                    'rate': str(item.unit_price),
                    'amount': str(item.subtotal),
                }
                if 'o.t' in desc_lower or 'ot ' in desc_lower or 'consumab' in desc_lower or 'cannula' in desc_lower or 'vicryl' in desc_lower or 'glove' in desc_lower or 'sevoflorine' in desc_lower:
                    ot_meds.append(row)
                else:
                    ward_meds.append(row)
            else:
                cat_key = item.item_type or 'GENERAL_SERVICE'
                cat_label = category_labels.get(cat_key, cat_key.replace('_', ' ').title())
                grp = category_groups.setdefault(cat_label, {'category': cat_label, 'sub_items': [], 'total': Decimal('0.00')})
                grp['sub_items'].append({
                    'description': item.description,
                    'quantity': item.quantity,
                    'unit_price': str(item.unit_price),
                    'subtotal': str(item.subtotal),
                })
                grp['total'] += item.subtotal

        summary_rows = [
            {
                'category': g['category'],
                'sub_items': g['sub_items'],
                'total': str(g['total']),
            }
            for g in category_groups.values()
        ]

        ot_meds_total = sum((Decimal(r['amount']) for r in ot_meds), Decimal('0.00'))
        ward_meds_total = sum((Decimal(r['amount']) for r in ward_meds), Decimal('0.00'))
        if ot_meds_total > Decimal('0.00'):
            summary_rows.append({
                'category': 'O.T. Medicines & Consumables Charges (See Annexure Page 3)',
                'sub_items': [],
                'total': str(ot_meds_total),
            })
        if ward_meds_total > Decimal('0.00'):
            summary_rows.append({
                'category': 'Ward Medicines (See Annexure Page 2)',
                'sub_items': [],
                'total': str(ward_meds_total),
            })

        # Receipt details (Page 4) — always reflect ACTUAL paid amount (never fabricate full payment on unpaid bills)
        latest_receipt = inv.issued_receipts.order_by('-payment_date').first()
        latest_payment = inv.payments.order_by('-payment_date').first()
        receipt_number = (
            latest_receipt.receipt_number
            if latest_receipt
            else (latest_payment.payment_number if latest_payment else f"RCP-{inv.invoice_number}")
        )
        cashier_name = (
            latest_receipt.cashier.user_profile.full_name
            if (latest_receipt and latest_receipt.cashier and latest_receipt.cashier.user_profile)
            else (
                latest_payment.received_by.user_profile.full_name
                if (latest_payment and latest_payment.received_by and latest_payment.received_by.user_profile)
                else prof.full_name
            )
        )
        paid_for_receipt = inv.paid_amount or Decimal('0.00')
        current_balance = inv.balance_amount or Decimal('0.00')
        towards_categories = ', '.join([r['category'].split('(')[0].strip() for r in summary_rows[:6]]) or inv.encounter_type

        # Other pending bills for the same patient (previous unpaid OPD / IPD / Lab / Pharmacy dues)
        other_pending_qs = _scope_by_hospital(
            Invoice.objects.filter(
                patient=pat,
                balance_amount__gt=Decimal('0.00'),
            ).exclude(
                id=inv.id
            ).exclude(
                status__in=[InvoiceStatus.CANCELLED, InvoiceStatus.PAID]
            ),
            hospital_id,
            is_super,
        ).order_by('invoice_date', 'created_at')

        previous_pending_bills = [
            {
                'id': str(ob.id),
                'invoice_number': ob.invoice_number,
                'invoice_date': ob.invoice_date.strftime('%d/%m/%Y') if ob.invoice_date else '',
                'encounter_type': ob.encounter_type or 'GENERAL',
                'status': ob.status,
                'total_amount': str(ob.total_amount),
                'paid_amount': str(ob.paid_amount),
                'balance_amount': str(ob.balance_amount),
            }
            for ob in other_pending_qs[:25]
        ]
        previous_pending_total = sum(
            (Decimal(b['balance_amount']) for b in previous_pending_bills), Decimal('0.00')
        )
        grand_total_payable = current_balance + previous_pending_total

        return Response(
            {
                'hospital': {
                    'name': hosp.name if hosp else (branch.name if branch else 'Merugu Multi-Specialty Hospital'),
                    'logo_url': getattr(hosp, 'logo_url', '') or '',
                    'address': getattr(branch, 'address', '') or getattr(branch, 'address_line1', '') or getattr(hosp, 'address', '') or '',
                    'city': getattr(branch, 'city', '') or getattr(hosp, 'city', '') or '',
                    'phone': getattr(branch, 'phone', '') or getattr(branch, 'phone_number', '') or getattr(hosp, 'contact_phone', '') or '',
                    'email': getattr(hosp, 'contact_email', '') or getattr(branch, 'email', '') or '',
                    'pan_number': getattr(hosp, 'pan_number', '') or 'AAIFP2516L',
                    'gstin': getattr(hosp, 'gst_number', '') or '36AAIFP25161Z2',
                    'branch_name': branch.name if branch else '',
                },
                'patient': {
                    'id': str(pat.id),
                    'full_name': up.full_name if up else '',
                    'mrn': pat.medical_record_number,
                    'age': age_str,
                    'gender': pat.gender or '',
                    'phone': up.phone_number if up else '',
                    'address': ', '.join(filter(None, [pat.address, pat.city, pat.state, pat.postal_code])),
                    'insurance_provider': pat.insurance_provider or '',
                    'insurance_policy_number': pat.insurance_policy_number or '',
                },
                'admission': {
                    'ip_number': adm.admission_number if adm else inv.invoice_number,
                    'encounter_type': inv.encounter_type,
                    'ward_name': adm.bed.ward.name if (adm and adm.bed and adm.bed.ward) else '',
                    'bed_number': adm.bed.bed_number if (adm and adm.bed) else '',
                    'consultant_name': consultant_name,
                    'consultant_specialty': consultant_spec,
                    'consultant_reg_no': consultant_reg,
                    'doa': doa_str,
                    'doop': doop_str,
                    'dod': dod_str,
                },
                'invoice': {
                    'id': str(inv.id),
                    'invoice_number': inv.invoice_number,
                    'receipt_number': receipt_number,
                    'invoice_date': inv.invoice_date.strftime('%d/%m/%Y') if inv.invoice_date else '',
                    'status': inv.status,
                    'subtotal': str(inv.subtotal),
                    'discount_amount': str(inv.discount_amount),
                    'tax_amount': str(inv.tax_amount),
                    'total_amount': str(inv.total_amount),
                    'paid_amount': str(paid_for_receipt),
                    'balance_amount': str(current_balance),
                    'is_pending': current_balance > Decimal('0.00'),
                    'total_in_words': _inr_amount_to_words(inv.total_amount),
                },
                'previous_pending_bills': previous_pending_bills,
                'previous_pending_total': str(previous_pending_total),
                'grand_total_payable': str(grand_total_payable),
                'grand_total_payable_in_words': _inr_amount_to_words(grand_total_payable),
                'summary_rows': summary_rows,
                'ward_medicines': {
                    'items': ward_meds,
                    'total': str(ward_meds_total),
                },
                'ot_medicines': {
                    'items': ot_meds,
                    'total': str(ot_meds_total),
                },
                'receipt': {
                    'receipt_number': receipt_number,
                    'payment_date': (
                        timezone.localtime(latest_payment.payment_date).strftime('%d/%m/%Y')
                        if (latest_payment and latest_payment.payment_date)
                        else (inv.invoice_date.strftime('%d/%m/%Y') if inv.invoice_date else '')
                    ),
                    'received_from': up.full_name if up else '',
                    'amount_paid': str(paid_for_receipt),
                    'amount_in_words': _inr_amount_to_words(paid_for_receipt),
                    'pending_balance': str(current_balance),
                    'is_unpaid': paid_for_receipt <= Decimal('0.00') and current_balance > Decimal('0.00'),
                    'is_partially_paid': paid_for_receipt > Decimal('0.00') and current_balance > Decimal('0.00'),
                    'payment_method': latest_payment.payment_method if latest_payment else ('PENDING' if paid_for_receipt <= Decimal('0.00') else 'CASH'),
                    'towards': towards_categories,
                    'cashier_name': cashier_name,
                    'insurance_claim_note': f"Claim submitted to {pat.insurance_provider}" if pat.insurance_provider else '',
                },
            },
            status=status.HTTP_200_OK,
        )
