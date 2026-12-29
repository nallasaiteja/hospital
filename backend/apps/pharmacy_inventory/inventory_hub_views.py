import uuid
from datetime import date, timedelta
from decimal import Decimal
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone
from rest_framework import status, views
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response

from apps.authentication.models import PatientProfile, StaffProfile
from apps.authentication.permissions import IsStaffMember
from apps.authentication.utils import get_staff_profile, get_user_profile
from apps.billing_finance.models import (
    ChargeItemType,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    Payment,
    PaymentMethod,
    PaymentReceipt,
)
from apps.core.models import AuditLog, Branch
from .models import (
    AdjustmentType,
    BatchStatus,
    CreditNoteStatus,
    DispenseItem,
    DispenseRecord,
    GoodsReceiptItem,
    GoodsReceiptNote,
    InvoicePaymentStatus,
    Medicine,
    MedicineBatch,
    MovementType,
    PurchaseOrder,
    PurchaseOrderItem,
    PurchaseOrderStatus,
    StockAdjustment,
    StockAdjustmentItem,
    StockMovement,
    Supplier,
    SupplierCreditNote,
    SupplierInvoice,
    SupplierReturn,
    SupplierReturnItem,
    SupplierReturnReason,
    WardStockRequest,
    WardStockRequestStatus,
)


def _resolve_hospital_and_branch(request, branch_id=None):
    user_prof = get_user_profile(request.user)
    staff = get_staff_profile(request.user)
    hospital = None
    if user_prof and getattr(user_prof, 'hospital', None):
        hospital = user_prof.hospital
    elif staff and getattr(staff, 'hospital', None):
        hospital = staff.hospital

    branch = None
    if branch_id:
        branch = Branch.objects.filter(id=branch_id).first()
    if not branch and staff and staff.branch:
        branch = staff.branch
    if not branch and hospital:
        branch = Branch.objects.filter(hospital=hospital).first()
    if not branch:
        branch = Branch.objects.first()
    if not hospital and branch and getattr(branch, 'hospital', None):
        hospital = branch.hospital

    is_super = bool(
        getattr(request.user, 'is_superuser', False)
        or (user_prof and user_prof.role and user_prof.role.name in ('SUPER_ADMIN', 'PLATFORM_SUPER_ADMIN'))
    )
    return user_prof, staff, hospital, branch, is_super


def _parse_date(val):
    if not val:
        return None
    try:
        return date.fromisoformat(str(val).strip()[:10])
    except Exception:
        return None


class InventoryHubSummaryView(views.APIView):
    """
    Unified Inventory Hub API:
    Returns Live Stock, Date-Filtered Purchases, Date-Filtered Sales/Issues,
    and Supplier Summary — connected to Pharmacy, Procurement, Billing & Finance.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    def get(self, request):
        branch_id = request.query_params.get('branch_id')
        date_from = _parse_date(request.query_params.get('date_from'))
        date_to = _parse_date(request.query_params.get('date_to'))
        supplier_id = request.query_params.get('supplier_id')
        search = (request.query_params.get('search') or '').strip().lower()

        _prof, _staff, hospital, _branch, is_super = _resolve_hospital_and_branch(request, branch_id)
        today = timezone.localdate()
        soon_date = today + timedelta(days=60)

        # 1. Live Stock (Medicines + Batches) + Alerts + Stock Valuation
        med_qs = Medicine.objects.filter(is_active=True).prefetch_related('batches__supplier')
        if not is_super and hospital:
            med_qs = med_qs.filter(Q(hospital=hospital) | Q(hospital__isnull=True))

        stock_items = []
        expired_batches = []
        expiring_soon_batches = []
        low_stock_items = []
        category_agg = {}
        total_units_in_stock = 0
        total_stock_value = Decimal('0.00')
        low_stock_count = 0
        expiring_soon_count = 0
        expired_count = 0
        ninety_days = today + timedelta(days=90)

        for med in med_qs.order_by('brand_name'):
            batches = list(med.batches.all())
            if branch_id:
                batches = [b for b in batches if str(b.branch_id) == str(branch_id)]
            active_batches = [b for b in batches if b.quantity_in_stock > 0]
            qty_sum = sum(b.quantity_in_stock for b in active_batches)
            nearest_exp = min((b.expiry_date for b in active_batches if b.expiry_date), default=None)
            latest_batch = active_batches[0] if active_batches else (batches[0] if batches else None)

            unit_cost = latest_batch.unit_purchase_cost if latest_batch else (med.standard_purchase_cost or Decimal('0.00'))
            unit_price = latest_batch.unit_selling_price if latest_batch else (med.standard_selling_price or Decimal('0.00'))
            sup_name = latest_batch.supplier.name if (latest_batch and latest_batch.supplier) else '—'
            reorder_lvl = getattr(med, 'reorder_level', 10) or 10
            is_low = qty_sum <= reorder_lvl
            is_expiring = bool(nearest_exp and today < nearest_exp <= soon_date)
            is_expired = bool(nearest_exp and nearest_exp <= today)

            # Collect batch-level expiry alerts & stock valuation
            item_val = Decimal('0.00')
            for b in active_batches:
                b_cost = b.unit_purchase_cost or unit_cost or Decimal('0.00')
                b_val = Decimal(str(b.quantity_in_stock)) * b_cost
                item_val += b_val
                if b.expiry_date:
                    days_left = (b.expiry_date - today).days
                    b_payload = {
                        'batch_id': str(b.id),
                        'medicine_id': str(med.id),
                        'item_name': med.brand_name,
                        'sku': med.code,
                        'batch_number': b.batch_number,
                        'expiry_date': str(b.expiry_date),
                        'days_left': days_left,
                        'quantity': b.quantity_in_stock,
                        'stock_value': str(b_val),
                        'supplier_id': str(b.supplier_id) if b.supplier_id else '',
                        'supplier_name': b.supplier.name if b.supplier else '—',
                    }
                    if days_left <= 0:
                        expired_batches.append(b_payload)
                    elif b.expiry_date <= ninety_days:
                        b_payload['severity'] = 'CRITICAL_30D' if days_left <= 30 else ('WARNING_60D' if days_left <= 60 else 'UPCOMING_90D')
                        expiring_soon_batches.append(b_payload)

            total_stock_value += item_val
            cat_label = med.get_item_type_display() if hasattr(med, 'get_item_type_display') else (med.item_type or 'Medicine')
            c_agg = category_agg.setdefault(cat_label, {'name': cat_label, 'units': 0, 'stock_value': Decimal('0.00'), 'items_count': 0})
            c_agg['units'] += qty_sum
            c_agg['stock_value'] += item_val
            c_agg['items_count'] += 1

            if search and search not in (med.brand_name or '').lower() and search not in (med.generic_name or '').lower() and search not in (med.code or '').lower():
                continue

            total_units_in_stock += qty_sum
            if is_low:
                low_stock_count += 1
                low_stock_items.append({
                    'medicine_id': str(med.id),
                    'item_name': med.brand_name,
                    'generic_name': med.generic_name,
                    'sku': med.code,
                    'total_stock': qty_sum,
                    'reorder_level': reorder_lvl,
                    'shortfall': max(0, reorder_lvl - qty_sum),
                    'supplier_name': sup_name,
                    'unit_purchase_cost': str(unit_cost),
                })
            if is_expiring:
                expiring_soon_count += 1
            if is_expired:
                expired_count += 1

            stock_items.append({
                'id': str(med.id),
                'sku': med.code,
                'brand_name': med.brand_name,
                'generic_name': med.generic_name,
                'item_type': med.item_type,
                'category': med.category,
                'dosage_form': med.dosage_form,
                'strength': med.strength,
                'pack_size': med.pack_size or '10 Tablet',
                'barcode': med.barcode or '',
                'hsn_code': med.hsn_code or '',
                'gst_percent': str(med.gst_percent if med.gst_percent is not None else Decimal('12.00')),
                'rack_number': med.rack_number or '',
                'drug_schedule': med.drug_schedule or 'OTC',
                'unit_of_measurement': med.unit_of_measurement,
                'total_stock': qty_sum,
                'reorder_level': reorder_lvl,
                'is_low_stock': is_low,
                'is_expiring_soon': is_expiring,
                'is_expired': is_expired,
                'nearest_expiry': str(nearest_exp) if nearest_exp else None,
                'unit_purchase_cost': str(unit_cost),
                'unit_selling_price': str(unit_price),
                'mrp': str(latest_batch.mrp if (latest_batch and latest_batch.mrp) else unit_price),
                'ptr': str(latest_batch.ptr if (latest_batch and latest_batch.ptr) else unit_cost),
                'pts': str(latest_batch.pts if (latest_batch and latest_batch.pts) else unit_cost),
                'stock_value': str(item_val),
                'supplier_name': sup_name,
                'batch_count': len(active_batches),
                'batches': [
                    {
                        'id': str(b.id),
                        'batch_number': b.batch_number,
                        'expiry_date': str(b.expiry_date) if b.expiry_date else '',
                        'quantity_in_stock': b.quantity_in_stock,
                        'mrp': str(b.mrp or b.unit_selling_price),
                        'ptr': str(b.ptr or b.unit_purchase_cost),
                        'pts': str(b.pts or b.unit_purchase_cost),
                        'gst_percent': str(b.gst_percent),
                        'hsn_code': b.hsn_code or med.hsn_code or '',
                        'rack_number': b.rack_number or med.rack_number or '',
                    }
                    for b in active_batches
                ],
            })

        expired_batches.sort(key=lambda x: x['days_left'])
        expiring_soon_batches.sort(key=lambda x: x['days_left'])
        low_stock_items.sort(key=lambda x: x['total_stock'])

        # 2. Purchases (GoodsReceiptItem — connected to PO, GRN & Supplier Invoices)
        grn_items_qs = GoodsReceiptItem.objects.select_related(
            'grn__supplier', 'grn__received_by__user_profile', 'grn__purchase_order', 'medicine'
        ).order_by('-grn__receipt_date', '-created_at')
        if not is_super and hospital:
            grn_items_qs = grn_items_qs.filter(Q(grn__hospital=hospital) | Q(grn__branch__hospital=hospital) | Q(grn__hospital__isnull=True))
        if branch_id:
            grn_items_qs = grn_items_qs.filter(grn__branch_id=branch_id)
        if date_from:
            grn_items_qs = grn_items_qs.filter(grn__receipt_date__date__gte=date_from)
        if date_to:
            grn_items_qs = grn_items_qs.filter(grn__receipt_date__date__lte=date_to)
        if supplier_id:
            grn_items_qs = grn_items_qs.filter(grn__supplier_id=supplier_id)

        purchases = []
        total_purchased_units = 0
        total_purchase_value = Decimal('0.00')
        supplier_agg = {}

        for gi in grn_items_qs[:200]:
            item_name = gi.medicine.brand_name if gi.medicine else 'Item'
            sup = gi.grn.supplier
            sup_name = sup.name if sup else 'Direct Supplier'
            if search and search not in item_name.lower() and search not in sup_name.lower() and search not in (gi.grn.grn_number or '').lower():
                continue

            qty = int(gi.quantity_accepted or gi.quantity_received or 0)
            line_total = Decimal(str(qty)) * (gi.unit_purchase_cost or Decimal('0.00'))
            total_purchased_units += qty
            total_purchase_value += line_total

            rec_date = timezone.localtime(gi.grn.receipt_date).strftime('%Y-%m-%d') if gi.grn.receipt_date else ''
            purchases.append({
                'id': str(gi.id),
                'date': rec_date,
                'grn_number': gi.grn.grn_number,
                'po_number': gi.grn.purchase_order.po_number if gi.grn.purchase_order else '',
                'challan_or_invoice': gi.grn.delivery_challan_number or '',
                'supplier_id': str(sup.id) if sup else '',
                'supplier_name': sup_name,
                'medicine_id': str(gi.medicine_id),
                'item_name': item_name,
                'batch_number': gi.batch_number,
                'expiry_date': str(gi.expiry_date) if gi.expiry_date else '',
                'quantity': qty,
                'unit_cost': str(gi.unit_purchase_cost),
                'selling_price': str(gi.unit_selling_price),
                'total_amount': str(line_total),
                'received_by': gi.grn.received_by.user_profile.full_name if (gi.grn.received_by and gi.grn.received_by.user_profile) else 'Inventory Staff',
            })

            if sup:
                agg = supplier_agg.setdefault(str(sup.id), {
                    'supplier_id': str(sup.id),
                    'supplier_name': sup.name,
                    'code': sup.code,
                    'phone': sup.phone,
                    'purchases_count': 0,
                    'units_taken': 0,
                    'total_purchased_amount': Decimal('0.00'),
                    'pending_payable': Decimal('0.00'),
                })
                agg['purchases_count'] += 1
                agg['units_taken'] += qty
                agg['total_purchased_amount'] += line_total

        # 3. Sales & Issues (DispenseItem from Pharmacy + Direct Counter/Ward StockMovements)
        disp_items_qs = DispenseItem.objects.select_related(
            'dispense_record__patient__user_profile',
            'dispense_record__pharmacist__user_profile',
            'batch__medicine',
        ).order_by('-dispense_record__dispensed_at', '-created_at')
        if not is_super and hospital:
            disp_items_qs = disp_items_qs.filter(
                Q(dispense_record__hospital=hospital)
                | Q(dispense_record__branch__hospital=hospital)
                | Q(dispense_record__hospital__isnull=True)
            )
        if branch_id:
            disp_items_qs = disp_items_qs.filter(dispense_record__branch_id=branch_id)
        if date_from:
            disp_items_qs = disp_items_qs.filter(dispense_record__dispensed_at__date__gte=date_from)
        if date_to:
            disp_items_qs = disp_items_qs.filter(dispense_record__dispensed_at__date__lte=date_to)

        sales = []
        seen_refs = set()
        total_sold_units = 0
        total_sales_value = Decimal('0.00')

        for di in disp_items_qs[:200]:
            dr = di.dispense_record
            item_name = di.batch.medicine.brand_name if (di.batch and di.batch.medicine) else 'Medicine'
            pat_name = dr.patient.user_profile.full_name if (dr.patient and dr.patient.user_profile) else 'Walk-In'
            pat_mrn = dr.patient.medical_record_number if dr.patient else ''
            if search and search not in item_name.lower() and search not in pat_name.lower() and search not in (dr.dispense_number or '').lower():
                continue

            qty = int(di.quantity or 0)
            amt = di.subtotal or (Decimal(str(qty)) * (di.unit_price or Decimal('0.00')))
            total_sold_units += qty
            total_sales_value += amt
            seen_refs.add(dr.dispense_number)

            sales.append({
                'id': str(di.id),
                'date': timezone.localtime(dr.dispensed_at).strftime('%Y-%m-%d') if dr.dispensed_at else '',
                'reference_number': dr.dispense_number,
                'customer_or_ward': f"{pat_name} ({dr.ward_location})" if dr.ward_location else pat_name,
                'patient_mrn': pat_mrn,
                'item_name': item_name,
                'batch_number': di.batch.batch_number if di.batch else '',
                'quantity': qty,
                'unit_price': str(di.unit_price),
                'total_amount': str(amt),
                'sale_type': 'IPD_WARD' if dr.is_ipd_issue else 'PHARMACY_SALE',
                'payment_status': dr.payment_status or 'PAID',
                'recorded_by': dr.pharmacist.user_profile.full_name if (dr.pharmacist and dr.pharmacist.user_profile) else 'Staff',
            })

        # Also include direct inventory sales/issues recorded via StockMovement without a DispenseRecord
        mov_sales_qs = StockMovement.objects.filter(
            movement_type__in=[MovementType.DISPENSE, MovementType.IPD_ISSUE],
            quantity_delta__lt=0,
        ).select_related('recorded_by__user_profile', 'batch__medicine').order_by('-created_at')
        if not is_super and hospital:
            mov_sales_qs = mov_sales_qs.filter(Q(hospital=hospital) | Q(branch__hospital=hospital) | Q(hospital__isnull=True))
        if branch_id:
            mov_sales_qs = mov_sales_qs.filter(branch_id=branch_id)
        if date_from:
            mov_sales_qs = mov_sales_qs.filter(created_at__date__gte=date_from)
        if date_to:
            mov_sales_qs = mov_sales_qs.filter(created_at__date__lte=date_to)

        for mv in mov_sales_qs[:200]:
            if mv.reference_document and mv.reference_document in seen_refs:
                continue
            item_name = mv.item_name or (mv.batch.medicine.brand_name if (mv.batch and mv.batch.medicine) else 'Item')
            if search and search not in item_name.lower() and search not in (mv.remarks or '').lower() and search not in (mv.reference_document or '').lower():
                continue

            qty = abs(int(mv.quantity_delta or 0))
            amt = abs(mv.total_cost or (Decimal(str(qty)) * (mv.unit_cost or Decimal('0.00'))))
            total_sold_units += qty
            total_sales_value += amt

            sales.append({
                'id': str(mv.id),
                'date': timezone.localtime(mv.created_at).strftime('%Y-%m-%d') if mv.created_at else '',
                'reference_number': mv.reference_document or f"ISS-{str(mv.id)[:8].upper()}",
                'customer_or_ward': mv.remarks or mv.location_name or 'Direct Counter / Ward',
                'patient_mrn': '',
                'item_name': item_name,
                'batch_number': mv.batch_reference or '',
                'quantity': qty,
                'unit_price': str(mv.unit_cost or Decimal('0.00')),
                'total_amount': str(amt),
                'sale_type': 'IPD_WARD' if mv.movement_type == MovementType.IPD_ISSUE else 'DIRECT_SALE',
                'payment_status': 'PAID',
                'recorded_by': mv.recorded_by.user_profile.full_name if (mv.recorded_by and mv.recorded_by.user_profile) else 'Inventory Staff',
            })

        sales.sort(key=lambda x: x.get('date', ''), reverse=True)

        # 4. Supplier Summary & Payables
        sup_qs = Supplier.objects.filter(is_active=True)
        if not is_super and hospital:
            sup_qs = sup_qs.filter(Q(hospital=hospital) | Q(hospital__isnull=True))

        sup_inv_qs = SupplierInvoice.objects.exclude(payment_status=InvoicePaymentStatus.PAID)
        if not is_super and hospital:
            sup_inv_qs = sup_inv_qs.filter(Q(hospital=hospital) | Q(branch__hospital=hospital) | Q(hospital__isnull=True))

        payable_by_sup = {}
        total_supplier_payable = Decimal('0.00')
        for si in sup_inv_qs:
            bal = max(Decimal('0.00'), (si.total_amount or Decimal('0.00')) - (si.paid_amount or Decimal('0.00')))
            payable_by_sup[str(si.supplier_id)] = payable_by_sup.get(str(si.supplier_id), Decimal('0.00')) + bal
            total_supplier_payable += bal

        supplier_summary = []
        for s in sup_qs.order_by('name'):
            sid = str(s.id)
            agg = supplier_agg.get(sid)
            pending_pay = payable_by_sup.get(sid, Decimal('0.00'))
            supplier_summary.append({
                'supplier_id': sid,
                'supplier_name': s.name,
                'code': s.code,
                'phone': s.phone,
                'category': s.category,
                'purchases_count': agg['purchases_count'] if agg else 0,
                'units_taken': agg['units_taken'] if agg else 0,
                'total_purchased_amount': str(agg['total_purchased_amount'] if agg else Decimal('0.00')),
                'pending_payable': str(pending_pay),
            })

        # 5. Returns & Write-Offs (Damaged, Expired, Supplier Returns)
        ret_qs = StockMovement.objects.filter(
            movement_type__in=[MovementType.ADJUSTMENT_DAMAGE, MovementType.RETURN]
        ).select_related('recorded_by__user_profile', 'batch__medicine').order_by('-created_at')
        if not is_super and hospital:
            ret_qs = ret_qs.filter(Q(hospital=hospital) | Q(branch__hospital=hospital) | Q(hospital__isnull=True))
        if branch_id:
            ret_qs = ret_qs.filter(branch_id=branch_id)
        if date_from:
            ret_qs = ret_qs.filter(created_at__date__gte=date_from)
        if date_to:
            ret_qs = ret_qs.filter(created_at__date__lte=date_to)

        returns_writeoffs = []
        total_writeoff_value = Decimal('0.00')
        for rv in ret_qs[:150]:
            val = abs(rv.total_cost or Decimal('0.00'))
            total_writeoff_value += val
            returns_writeoffs.append({
                'id': str(rv.id),
                'date': timezone.localtime(rv.created_at).strftime('%Y-%m-%d') if rv.created_at else '',
                'reference_number': rv.reference_document or f"ADJ-{str(rv.id)[:6].upper()}",
                'movement_type': rv.movement_type,
                'item_name': rv.item_name or (rv.batch.medicine.brand_name if (rv.batch and rv.batch.medicine) else 'Item'),
                'batch_number': rv.batch_reference or '',
                'quantity': abs(int(rv.quantity_delta or 0)),
                'unit_cost': str(rv.unit_cost or Decimal('0.00')),
                'total_value': str(val),
                'remarks': rv.remarks or '',
                'recorded_by': rv.recorded_by.user_profile.full_name if (rv.recorded_by and rv.recorded_by.user_profile) else 'Staff',
            })

        # 6. Analytics Datasets (for 2D / 3D Charts)
        daily_map = {}
        for p in purchases:
            d = p['date']
            if not d:
                continue
            slot = daily_map.setdefault(d, {'date': d, 'purchase_value': Decimal('0.00'), 'sales_value': Decimal('0.00'), 'purchase_units': 0, 'sales_units': 0})
            slot['purchase_value'] += Decimal(p['total_amount'] or '0')
            slot['purchase_units'] += int(p['quantity'] or 0)
        for s in sales:
            d = s['date']
            if not d:
                continue
            slot = daily_map.setdefault(d, {'date': d, 'purchase_value': Decimal('0.00'), 'sales_value': Decimal('0.00'), 'purchase_units': 0, 'sales_units': 0})
            slot['sales_value'] += Decimal(s['total_amount'] or '0')
            slot['sales_units'] += int(s['quantity'] or 0)

        daily_trend = [
            {
                'date': v['date'],
                'label': v['date'][5:],
                'purchase_value': float(v['purchase_value']),
                'sales_value': float(v['sales_value']),
                'purchase_units': v['purchase_units'],
                'sales_units': v['sales_units'],
            }
            for v in sorted(daily_map.values(), key=lambda x: x['date'])[-14:]
        ]

        item_sales_map = {}
        for s in sales:
            key = s['item_name']
            slot = item_sales_map.setdefault(key, {'item_name': key, 'units_sold': 0, 'revenue': Decimal('0.00')})
            slot['units_sold'] += int(s['quantity'] or 0)
            slot['revenue'] += Decimal(s['total_amount'] or '0')
        top_selling_items = [
            {'item_name': x['item_name'], 'units_sold': x['units_sold'], 'revenue': float(x['revenue'])}
            for x in sorted(item_sales_map.values(), key=lambda r: (r['revenue'], r['units_sold']), reverse=True)[:8]
        ]

        top_suppliers = [
            {
                'supplier_name': s['supplier_name'],
                'units_taken': s['units_taken'],
                'purchase_value': float(Decimal(s['total_purchased_amount'])),
                'pending_payable': float(Decimal(s['pending_payable'])),
            }
            for s in sorted(supplier_summary, key=lambda r: (Decimal(r['total_purchased_amount']), r['units_taken']), reverse=True)[:8]
        ]

        category_breakdown = [
            {
                'name': c['name'],
                'units': c['units'],
                'items_count': c['items_count'],
                'stock_value': float(c['stock_value']),
            }
            for c in sorted(category_agg.values(), key=lambda r: r['units'], reverse=True)
        ]

        healthy_count = max(0, len(stock_items) - low_stock_count)

        # Pending & recent Ward / Staff Stock Requests
        wreq_qs = WardStockRequest.objects.select_related(
            'medicine', 'requested_by__user_profile__role', 'processed_by__user_profile', 'patient__user_profile'
        ).order_by('-created_at')
        if not is_super and hospital:
            wreq_qs = wreq_qs.filter(Q(hospital=hospital) | Q(branch__hospital=hospital) | Q(hospital__isnull=True))
        if branch_id:
            wreq_qs = wreq_qs.filter(branch_id=branch_id)
        stock_by_med = {it['id']: it['total_stock'] for it in stock_items}
        ward_requests = [
            {
                'id': str(wr.id),
                'request_number': wr.request_number,
                'created_at': timezone.localtime(wr.created_at).strftime('%Y-%m-%d %H:%M') if wr.created_at else '',
                'requested_by_name': wr.requested_by.user_profile.full_name if (wr.requested_by and wr.requested_by.user_profile) else 'Staff',
                'requester_role': wr.requester_role or (wr.requested_by.user_profile.role.name if (wr.requested_by and wr.requested_by.user_profile and wr.requested_by.user_profile.role) else ''),
                'ward_or_department': wr.ward_or_department,
                'medicine_id': str(wr.medicine_id),
                'item_name': wr.medicine.brand_name if wr.medicine else 'Item',
                'available_stock': stock_by_med.get(str(wr.medicine_id), 0),
                'quantity_requested': wr.quantity_requested,
                'quantity_issued': wr.quantity_issued,
                'urgency': wr.urgency,
                'patient_id': str(wr.patient_id) if wr.patient_id else '',
                'patient_name': wr.patient.user_profile.full_name if (wr.patient and wr.patient.user_profile) else '',
                'patient_mrn': wr.patient.medical_record_number if wr.patient else '',
                'notes': wr.notes,
                'status': wr.status,
                'processed_by_name': wr.processed_by.user_profile.full_name if (wr.processed_by and wr.processed_by.user_profile) else '',
                'processed_at': timezone.localtime(wr.processed_at).strftime('%Y-%m-%d %H:%M') if wr.processed_at else '',
                'rejection_reason': wr.rejection_reason,
                'issue_reference': wr.issue_reference,
            }
            for wr in wreq_qs[:150]
        ]
        pending_ward_requests_count = sum(1 for wr in ward_requests if wr['status'] == WardStockRequestStatus.PENDING)

        return Response({
            'filters': {
                'date_from': str(date_from) if date_from else '',
                'date_to': str(date_to) if date_to else '',
                'supplier_id': supplier_id or '',
            },
            'kpis': {
                'total_items_catalog': len(stock_items),
                'total_units_in_stock': total_units_in_stock,
                'total_stock_value': str(total_stock_value),
                'low_stock_count': low_stock_count,
                'expiring_soon_count': len(expiring_soon_batches),
                'expired_count': len(expired_batches),
                'total_purchased_units': total_purchased_units,
                'total_purchase_value': str(total_purchase_value),
                'total_sold_units': total_sold_units,
                'total_sales_value': str(total_sales_value),
                'total_writeoff_value': str(total_writeoff_value),
                'total_suppliers': len(supplier_summary),
                'total_supplier_payable': str(total_supplier_payable),
                'pending_ward_requests_count': pending_ward_requests_count,
            },
            'stock_items': stock_items,
            'purchases': purchases,
            'sales': sales,
            'supplier_summary': supplier_summary,
            'alerts': {
                'expired_batches': expired_batches,
                'expiring_soon_batches': expiring_soon_batches,
                'low_stock_items': low_stock_items,
            },
            'returns_writeoffs': returns_writeoffs,
            'ward_requests': ward_requests,
            'analytics': {
                'daily_trend': daily_trend,
                'category_breakdown': category_breakdown,
                'top_selling_items': top_selling_items,
                'top_suppliers': top_suppliers,
                'stock_health': {
                    'healthy_count': healthy_count,
                    'low_stock_count': low_stock_count,
                    'expiring_soon_count': len(expiring_soon_batches),
                    'expired_count': len(expired_batches),
                    'total_stock_value': float(total_stock_value),
                },
            },
        })


class InventoryQuickPurchaseView(views.APIView):
    """
    One-step Purchase (Stock In):
    Updates MedicineBatch (live stock for Pharmacy/Wards), creates PO + GRN + SupplierInvoice,
    logs StockMovement, and auto-posts to General Ledger / Finance.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    @transaction.atomic
    def post(self, request):
        data = request.data
        _prof, staff, hospital, branch, _is_super = _resolve_hospital_and_branch(request, data.get('branch_id'))
        if not staff:
            staff = StaffProfile.objects.first()

        supplier_id = data.get('supplier_id')
        medicine_id = data.get('medicine_id')
        try:
            quantity = int(data.get('quantity') or 0)
            unit_cost = Decimal(str(data.get('unit_cost') or '0'))
            selling_price = Decimal(str(data.get('selling_price') or unit_cost))
        except Exception:
            return Response({'error': 'Invalid quantity or price values.'}, status=status.HTTP_400_BAD_REQUEST)

        if not supplier_id or not medicine_id:
            return Response({'error': 'Supplier and Item/Medicine are required.'}, status=status.HTTP_400_BAD_REQUEST)
        if quantity <= 0:
            return Response({'error': 'Quantity must be greater than zero.'}, status=status.HTTP_400_BAD_REQUEST)
        if unit_cost < 0:
            return Response({'error': 'Unit cost cannot be negative.'}, status=status.HTTP_400_BAD_REQUEST)

        supplier = Supplier.objects.filter(id=supplier_id).first()
        medicine = Medicine.objects.filter(id=medicine_id).first()
        if not supplier or not medicine:
            return Response({'error': 'Selected supplier or medicine was not found.'}, status=status.HTTP_404_NOT_FOUND)

        today = timezone.localdate()
        expiry_date = _parse_date(data.get('expiry_date')) or (today + timedelta(days=365))
        batch_number = (data.get('batch_number') or '').strip() or f"BAT-{today.strftime('%Y%m')}-{uuid.uuid4().hex[:4].upper()}"
        inv_num = (data.get('invoice_number') or '').strip() or f"SINV-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
        pay_status = (data.get('payment_status') or InvoicePaymentStatus.UNPAID).strip().upper()
        if pay_status not in (InvoicePaymentStatus.UNPAID, InvoicePaymentStatus.PARTIALLY_PAID, InvoicePaymentStatus.PAID):
            pay_status = InvoicePaymentStatus.UNPAID
        notes = (data.get('notes') or '').strip()

        total_amount = Decimal(str(quantity)) * unit_cost
        po_number = f"PO-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
        grn_number = f"GRN-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"

        # 1. Create received PurchaseOrder + item
        po = PurchaseOrder.objects.create(
            hospital=hospital,
            po_number=po_number,
            branch=branch,
            supplier=supplier,
            ordered_by=staff,
            order_date=today,
            expected_delivery_date=today,
            status=PurchaseOrderStatus.RECEIVED,
            approval_status='APPROVED',
            approved_by=staff,
            approved_at=timezone.now(),
            subtotal_amount=total_amount,
            total_amount=total_amount,
            notes=notes or f"Direct inventory purchase recorded by {staff.user_profile.full_name}",
        )
        po_item = PurchaseOrderItem.objects.create(
            hospital=hospital,
            purchase_order=po,
            medicine=medicine,
            item_name=medicine.brand_name,
            quantity=quantity,
            quantity_received=quantity,
            unit_cost=unit_cost,
            subtotal=total_amount,
        )

        # 2. Update or create MedicineBatch (live stock for Pharmacy & Wards)
        batch, created = MedicineBatch.objects.select_for_update().get_or_create(
            branch=branch,
            medicine=medicine,
            batch_number=batch_number,
            defaults={
                'hospital': hospital,
                'supplier': supplier,
                'expiry_date': expiry_date,
                'quantity_in_stock': 0,
                'unit_purchase_cost': unit_cost,
                'unit_selling_price': selling_price,
                'status': BatchStatus.AVAILABLE,
                'location_name': 'Central Pharmacy',
            },
        )
        prev_stock = batch.quantity_in_stock
        batch.quantity_in_stock = prev_stock + quantity
        batch.unit_purchase_cost = unit_cost
        batch.unit_selling_price = selling_price
        batch.supplier = supplier
        batch.expiry_date = expiry_date
        batch.status = BatchStatus.AVAILABLE
        batch.save()

        # 3. Create GoodsReceiptNote + item
        grn = GoodsReceiptNote.objects.create(
            hospital=hospital,
            grn_number=grn_number,
            branch=branch,
            supplier=supplier,
            purchase_order=po,
            delivery_challan_number=inv_num,
            received_by=staff,
            receipt_date=timezone.now(),
            total_received_value=total_amount,
            notes=notes,
        )
        GoodsReceiptItem.objects.create(
            hospital=hospital,
            grn=grn,
            medicine=medicine,
            po_item=po_item,
            quantity_received=quantity,
            quantity_accepted=quantity,
            batch_number=batch_number,
            expiry_date=expiry_date,
            unit_purchase_cost=unit_cost,
            unit_selling_price=selling_price,
            created_batch=batch,
        )

        # 4. Create SupplierInvoice for Accounts Payable / Finance
        paid_amt = total_amount if pay_status == InvoicePaymentStatus.PAID else Decimal('0.00')
        if not SupplierInvoice.objects.filter(supplier=supplier, invoice_number=inv_num).exists():
            SupplierInvoice.objects.create(
                hospital=hospital,
                invoice_number=inv_num,
                supplier=supplier,
                branch=branch,
                purchase_order=po,
                grn=grn,
                invoice_date=today,
                due_date=today + timedelta(days=supplier.payment_terms_days or 30),
                subtotal_amount=total_amount,
                total_amount=total_amount,
                paid_amount=paid_amt,
                payment_status=pay_status,
                is_approved=True,
                approved_by=staff,
                notes=notes,
            )

        # 5. Stock Movement ledger
        StockMovement.objects.create(
            hospital=hospital,
            branch=branch,
            batch=batch,
            item_name=medicine.brand_name,
            batch_reference=batch_number,
            location_name=batch.location_name,
            movement_type=MovementType.PURCHASE_RECEIPT,
            quantity_delta=quantity,
            previous_stock=prev_stock,
            new_stock=batch.quantity_in_stock,
            unit_cost=unit_cost,
            total_cost=total_amount,
            reference_document=grn_number,
            recorded_by=staff,
            remarks=f"Purchased from {supplier.name} (Bill: {inv_num})",
        )

        # Sync Medicine standard rates so Pharmacy & Doctors see up-to-date prices
        med_updates = []
        if unit_cost > Decimal('0.00') and medicine.standard_purchase_cost != unit_cost:
            medicine.standard_purchase_cost = unit_cost
            med_updates.append('standard_purchase_cost')
        if selling_price > Decimal('0.00') and medicine.standard_selling_price != selling_price:
            medicine.standard_selling_price = selling_price
            med_updates.append('standard_selling_price')
        if med_updates:
            medicine.save(update_fields=med_updates)

        # 6. Auto-post to General Ledger / Finance (real GL event types)
        try:
            from apps.billing_finance.general_ledger_service import GeneralLedgerService
            if total_amount > Decimal('0.00'):
                GeneralLedgerService.auto_post_module_event(
                    event_type='SUPPLIER_INVOICE',
                    payload={
                        'source_id': str(grn.id),
                        'source_module': 'INVENTORY_PURCHASE',
                        'amount': total_amount,
                        'reference': grn_number,
                        'narration': f"Inventory purchase {grn_number}: {quantity} x {medicine.brand_name} from {supplier.name}",
                        'branch_id': branch.id if branch else None,
                        'date': today,
                    },
                    staff_profile=staff,
                )
                if pay_status == InvoicePaymentStatus.PAID:
                    GeneralLedgerService.auto_post_module_event(
                        event_type='SUPPLIER_PAYMENT',
                        payload={
                            'source_id': f"{grn.id}-PAY",
                            'source_module': 'INVENTORY_PURCHASE_PAYMENT',
                            'amount': total_amount,
                            'reference': inv_num,
                            'narration': f"Immediate payment for purchase {grn_number} ({supplier.name})",
                            'branch_id': branch.id if branch else None,
                            'date': today,
                        },
                        staff_profile=staff,
                    )
        except Exception:
            pass

        return Response({
            'message': f"Purchased {quantity} x {medicine.brand_name} from {supplier.name} (GRN: {grn_number}). Live stock is now {batch.quantity_in_stock}.",
            'grn_number': grn_number,
            'po_number': po_number,
            'invoice_number': inv_num,
            'new_stock': batch.quantity_in_stock,
            'total_amount': str(total_amount),
        }, status=status.HTTP_201_CREATED)


class InventoryQuickSaleView(views.APIView):
    """
    One-step Sale / Ward Stock Issue:
    Deducts FEFO stock from MedicineBatch (live sync with Pharmacy), logs StockMovement,
    and if linked to a Patient, creates DispenseRecord + Invoice (and Payment if paid)
    so Billing, Receptionist, Final Bill & Finance P&L all update automatically.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    @transaction.atomic
    def post(self, request):
        data = request.data
        _prof, staff, hospital, branch, _is_super = _resolve_hospital_and_branch(request, data.get('branch_id'))
        if not staff:
            staff = StaffProfile.objects.first()

        medicine_id = data.get('medicine_id')
        try:
            quantity = int(data.get('quantity') or 0)
            override_price = data.get('unit_price')
            unit_price_override = Decimal(str(override_price)) if override_price not in (None, '') else None
        except Exception:
            return Response({'error': 'Invalid quantity or price.'}, status=status.HTTP_400_BAD_REQUEST)

        if not medicine_id or quantity <= 0:
            return Response({'error': 'Item/Medicine and positive Quantity are required.'}, status=status.HTTP_400_BAD_REQUEST)

        medicine = Medicine.objects.filter(id=medicine_id).first()
        if not medicine:
            return Response({'error': 'Medicine/Item not found.'}, status=status.HTTP_404_NOT_FOUND)

        sale_type = (data.get('sale_type') or 'DIRECT_SALE').strip().upper()
        patient_id = data.get('patient_id') or None
        buyer_or_ward = (data.get('ward_or_buyer_name') or '').strip()
        payment_method = (data.get('payment_method') or PaymentMethod.CASH).strip().upper()
        mark_paid = payment_method != 'PENDING'
        notes = (data.get('notes') or '').strip()

        today = timezone.localdate()
        batches_qs = MedicineBatch.objects.select_for_update().filter(
            medicine=medicine,
            quantity_in_stock__gt=0,
            expiry_date__gte=today,
        ).order_by('expiry_date', 'created_at')
        if branch:
            branch_batches = list(batches_qs.filter(branch=branch))
            batches = branch_batches if branch_batches else list(batches_qs)
        else:
            batches = list(batches_qs)

        total_avail = sum(b.quantity_in_stock for b in batches)
        if total_avail < quantity:
            return Response(
                {'error': f"Insufficient stock for {medicine.brand_name}. Available: {total_avail}, Requested: {quantity}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ref_num = f"{'ISS' if sale_type == 'WARD_ISSUE' else 'SAL'}-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
        remaining = quantity
        deducted_batches = []
        total_sale_amount = Decimal('0.00')

        for batch in batches:
            if remaining <= 0:
                break
            take = min(batch.quantity_in_stock, remaining)
            prev = batch.quantity_in_stock
            batch.quantity_in_stock = prev - take
            batch.save(update_fields=['quantity_in_stock'])

            price = unit_price_override if unit_price_override is not None else (batch.unit_selling_price or batch.unit_purchase_cost or Decimal('0.00'))
            line_total = Decimal(str(take)) * price
            total_sale_amount += line_total
            deducted_batches.append((batch, take, price, line_total))

            StockMovement.objects.create(
                hospital=hospital,
                branch=batch.branch,
                batch=batch,
                item_name=medicine.brand_name,
                batch_reference=batch.batch_number,
                location_name=batch.location_name,
                movement_type=MovementType.IPD_ISSUE if sale_type == 'WARD_ISSUE' else MovementType.DISPENSE,
                quantity_delta=-take,
                previous_stock=prev,
                new_stock=batch.quantity_in_stock,
                unit_cost=price,
                total_cost=line_total,
                reference_document=ref_num,
                recorded_by=staff,
                remarks=buyer_or_ward or notes or ('Ward Issue' if sale_type == 'WARD_ISSUE' else 'Direct Counter Sale'),
            )
            remaining -= take

        # If linked to a Patient, sync with active IPD Admission Invoice (for Ward Issues)
        # or create a Pharmacy Invoice + PaymentReceipt + DispenseRecord for full EMR/Billing/Final Bill sync
        invoice_number = None
        if patient_id:
            patient = PatientProfile.objects.filter(id=patient_id).first()
            if patient:
                inv = None
                if sale_type == 'WARD_ISSUE':
                    try:
                        from apps.clinical.models import InpatientAdmission, AdmissionStatus
                        active_adm = (
                            InpatientAdmission.objects.select_related('invoice')
                            .filter(
                                patient=patient,
                                status__in=[AdmissionStatus.ADMITTED, AdmissionStatus.AWAITING_DISCHARGE],
                            )
                            .order_by('-admission_date')
                            .first()
                        )
                        if active_adm and active_adm.invoice and active_adm.invoice.status != InvoiceStatus.CANCELLED:
                            inv = active_adm.invoice
                    except Exception:
                        inv = None

                if inv is not None:
                    # Append directly onto active IPD Admission Invoice (syncs Running Bill & Final Bill Packet Page 2!)
                    InvoiceItem.objects.create(
                        invoice=inv,
                        item_type=ChargeItemType.PHARMACY,
                        description=f"Ward Medicine: {medicine.brand_name} (Qty: {quantity})",
                        source_reference=f"INVENTORY_SALE:{ref_num}",
                        quantity=quantity,
                        unit_price=total_sale_amount / Decimal(str(quantity)),
                        subtotal=total_sale_amount,
                    )
                    if mark_paid and total_sale_amount > Decimal('0.00'):
                        pmt = Payment.objects.create(
                            hospital=hospital,
                            payment_number=f"PAY-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}",
                            invoice=inv,
                            patient=patient,
                            branch=branch,
                            amount=total_sale_amount,
                            payment_method=payment_method if payment_method in dict(PaymentMethod.choices) else PaymentMethod.CASH,
                            received_by=staff,
                            payment_date=timezone.now(),
                        )
                        inv.paid_amount = (inv.paid_amount or Decimal('0.00')) + total_sale_amount
                        inv.recalculate_totals()
                        PaymentReceipt.objects.create(
                            hospital=hospital,
                            receipt_number=f"RCP-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}",
                            invoice=inv,
                            payment=pmt,
                            patient=patient,
                            amount_paid=total_sale_amount,
                            balance_after_payment=inv.balance_amount,
                            cashier=staff,
                            payment_method=pmt.payment_method,
                            payment_date=timezone.now(),
                        )
                    else:
                        inv.recalculate_totals()
                    invoice_number = inv.invoice_number
                else:
                    inv_num = f"INV-PHM-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
                    inv = Invoice.objects.create(
                        hospital=hospital,
                        invoice_number=inv_num,
                        patient=patient,
                        branch=branch,
                        encounter_type='IPD' if sale_type == 'WARD_ISSUE' else 'PHARMACY',
                        invoice_date=today,
                        subtotal=total_sale_amount,
                        total_amount=total_sale_amount,
                        paid_amount=total_sale_amount if mark_paid else Decimal('0.00'),
                        balance_amount=Decimal('0.00') if mark_paid else total_sale_amount,
                        status=InvoiceStatus.PAID if mark_paid else InvoiceStatus.ISSUED,
                        notes=f"Inventory Sale/Issue ({ref_num}) - {buyer_or_ward or medicine.brand_name}",
                    )
                    InvoiceItem.objects.create(
                        invoice=inv,
                        item_type=ChargeItemType.PHARMACY,
                        description=f"{medicine.brand_name} (Qty: {quantity})",
                        source_reference=f"INVENTORY_SALE:{ref_num}",
                        quantity=quantity,
                        unit_price=total_sale_amount / Decimal(str(quantity)),
                        subtotal=total_sale_amount,
                    )
                    if mark_paid and total_sale_amount > Decimal('0.00'):
                        pmt = Payment.objects.create(
                            hospital=hospital,
                            payment_number=f"PAY-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}",
                            invoice=inv,
                            patient=patient,
                            branch=branch,
                            amount=total_sale_amount,
                            payment_method=payment_method if payment_method in dict(PaymentMethod.choices) else PaymentMethod.CASH,
                            received_by=staff,
                            payment_date=timezone.now(),
                        )
                        PaymentReceipt.objects.create(
                            hospital=hospital,
                            receipt_number=f"RCP-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}",
                            invoice=inv,
                            payment=pmt,
                            patient=patient,
                            amount_paid=total_sale_amount,
                            balance_after_payment=Decimal('0.00'),
                            cashier=staff,
                            payment_method=pmt.payment_method,
                            payment_date=timezone.now(),
                        )
                    invoice_number = inv_num

                dr = DispenseRecord.objects.create(
                    hospital=hospital,
                    dispense_number=ref_num,
                    patient=patient,
                    pharmacist=staff,
                    branch=branch,
                    dispensed_at=timezone.now(),
                    total_amount=total_sale_amount,
                    payment_status='PAID' if mark_paid else 'PENDING',
                    invoice=inv,
                    is_ipd_issue=(sale_type == 'WARD_ISSUE'),
                    ward_location=buyer_or_ward if sale_type == 'WARD_ISSUE' else '',
                )
                for batch, take, price, line_total in deducted_batches:
                    DispenseItem.objects.create(
                        hospital=hospital,
                        dispense_record=dr,
                        batch=batch,
                        quantity=take,
                        unit_price=price,
                        unit_cost=batch.unit_purchase_cost or Decimal('0.00'),
                        subtotal=line_total,
                    )

        # Auto-post sale to General Ledger / Finance (real GL event types for P&L, Balance Sheet & Cash Flow)
        try:
            from apps.billing_finance.general_ledger_service import GeneralLedgerService
            if total_sale_amount > Decimal('0.00'):
                GeneralLedgerService.auto_post_module_event(
                    event_type='CREDIT_PATIENT_BILLING',
                    payload={
                        'source_id': ref_num,
                        'source_module': 'INVENTORY_SALE',
                        'encounter_type': 'IPD' if sale_type == 'WARD_ISSUE' else 'OPD',
                        'amount': total_sale_amount,
                        'reference': invoice_number or ref_num,
                        'narration': f"Inventory sale/issue {ref_num}: {quantity} x {medicine.brand_name}",
                        'branch_id': branch.id if branch else None,
                        'date': today,
                    },
                    staff_profile=staff,
                )
                if mark_paid:
                    GeneralLedgerService.auto_post_module_event(
                        event_type='PATIENT_CASH_COLLECTION',
                        payload={
                            'source_id': f"{ref_num}-CASH",
                            'source_module': 'INVENTORY_SALE_COLLECTION',
                            'amount': total_sale_amount,
                            'payment_method': payment_method,
                            'reference': invoice_number or ref_num,
                            'narration': f"Cash/UPI receipt for inventory sale {ref_num}",
                            'branch_id': branch.id if branch else None,
                            'date': today,
                        },
                        staff_profile=staff,
                    )
        except Exception:
            pass

        return Response({
            'message': f"Recorded {'Ward Issue' if sale_type == 'WARD_ISSUE' else 'Sale'} of {quantity} x {medicine.brand_name} (Ref: {ref_num}, Total: ₹{total_sale_amount}).",
            'reference_number': ref_num,
            'invoice_number': invoice_number,
            'total_amount': str(total_sale_amount),
        }, status=status.HTTP_201_CREATED)


class InventoryQuickReturnWriteOffView(views.APIView):
    """
    One-step Expired/Damaged Write-Off or Return to Supplier:
    Deducts live stock from MedicineBatch, updates batch status if depleted,
    logs StockMovement (ADJUSTMENT_DAMAGE or RETURN), and writes AuditLog.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    @transaction.atomic
    def post(self, request):
        data = request.data
        _prof, staff, hospital, branch, _is_super = _resolve_hospital_and_branch(request, data.get('branch_id'))
        if not staff:
            staff = StaffProfile.objects.first()

        medicine_id = data.get('medicine_id')
        batch_id = data.get('batch_id') or None
        action_type = (data.get('action_type') or 'WRITE_OFF_EXPIRED').strip().upper()
        reason = (data.get('reason') or '').strip()

        try:
            quantity = int(data.get('quantity') or 0)
        except Exception:
            return Response({'error': 'Invalid quantity.'}, status=status.HTTP_400_BAD_REQUEST)

        if quantity <= 0:
            return Response({'error': 'Quantity must be greater than zero.'}, status=status.HTTP_400_BAD_REQUEST)

        batch = None
        if batch_id:
            batch = MedicineBatch.objects.select_for_update(of=('self',)).select_related('medicine', 'supplier').filter(id=batch_id).first()
        elif medicine_id:
            qs = MedicineBatch.objects.select_for_update(of=('self',)).select_related('medicine', 'supplier').filter(
                medicine_id=medicine_id, quantity_in_stock__gt=0
            ).order_by('expiry_date', 'created_at')
            if branch:
                batch = qs.filter(branch=branch).first() or qs.first()
            else:
                batch = qs.first()

        if not batch:
            return Response({'error': 'No active stock batch found for the selected item.'}, status=status.HTTP_404_NOT_FOUND)
        if batch.quantity_in_stock < quantity:
            return Response(
                {'error': f"Batch {batch.batch_number} only has {batch.quantity_in_stock} units in stock."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        prev_stock = batch.quantity_in_stock
        batch.quantity_in_stock = prev_stock - quantity
        if batch.quantity_in_stock == 0:
            if action_type == 'WRITE_OFF_EXPIRED':
                batch.status = BatchStatus.EXPIRED
            elif action_type == 'WRITE_OFF_DAMAGED':
                batch.status = BatchStatus.DAMAGED
        batch.save(update_fields=['quantity_in_stock', 'status'])

        today = timezone.localdate()
        is_supplier_return = action_type == 'SUPPLIER_RETURN'
        ref_num = f"{'RET' if is_supplier_return else 'WOF'}-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
        unit_cost = batch.unit_purchase_cost or Decimal('0.00')
        total_val = Decimal(str(quantity)) * unit_cost
        label_reason = reason or (
            f"Returned to supplier ({batch.supplier.name if batch.supplier else 'Vendor'})"
            if is_supplier_return
            else ('Expired stock write-off' if action_type == 'WRITE_OFF_EXPIRED' else 'Damaged stock write-off')
        )

        StockMovement.objects.create(
            hospital=hospital,
            branch=batch.branch,
            batch=batch,
            item_name=batch.medicine.brand_name,
            batch_reference=batch.batch_number,
            location_name=batch.location_name,
            movement_type=MovementType.RETURN if is_supplier_return else MovementType.ADJUSTMENT_DAMAGE,
            quantity_delta=-quantity,
            previous_stock=prev_stock,
            new_stock=batch.quantity_in_stock,
            unit_cost=unit_cost,
            total_cost=total_val,
            reference_document=ref_num,
            recorded_by=staff,
            remarks=label_reason,
        )

        # Cross-module sync: Procurement (SupplierReturn + CreditNote + GL) OR Pharmacy (StockAdjustment)
        if is_supplier_return and batch.supplier:
            sret = SupplierReturn.objects.create(
                hospital=hospital,
                return_number=ref_num,
                branch=batch.branch,
                supplier=batch.supplier,
                returned_by=staff,
                return_date=today,
                reason_type=SupplierReturnReason.DAMAGED,
                reason_details=label_reason,
                status='CREDIT_ISSUED',
                total_return_value=total_val,
            )
            SupplierReturnItem.objects.create(
                hospital=hospital,
                supplier_return=sret,
                medicine=batch.medicine,
                batch=batch,
                item_name=batch.medicine.brand_name,
                quantity_returned=quantity,
                unit_cost=unit_cost,
                subtotal=total_val,
            )
            if total_val > Decimal('0.00'):
                cn_num = f"CN-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
                SupplierCreditNote.objects.create(
                    hospital=hospital,
                    credit_note_number=cn_num,
                    supplier=batch.supplier,
                    branch=batch.branch,
                    supplier_return=sret,
                    credit_date=today,
                    total_credit_amount=total_val,
                    utilized_amount=Decimal('0.00'),
                    remaining_balance=total_val,
                    status=CreditNoteStatus.APPROVED,
                    reason=label_reason,
                    approved_by=staff,
                )
                try:
                    from apps.billing_finance.general_ledger_service import GeneralLedgerService
                    GeneralLedgerService.auto_post_module_event(
                        event_type='SUPPLIER_RETURN_CREDIT',
                        payload={
                            'source_id': str(sret.id),
                            'source_module': 'SUPPLIER_RETURN',
                            'amount': total_val,
                            'reference': cn_num,
                            'narration': f"Supplier return {ref_num} ({batch.supplier.name}): {quantity} x {batch.medicine.brand_name}",
                            'branch_id': batch.branch.id if batch.branch else None,
                            'date': today,
                        },
                        staff_profile=staff,
                    )
                except Exception:
                    pass
        else:
            adj_type = AdjustmentType.EXPIRY_QUARANTINE if action_type == 'WRITE_OFF_EXPIRED' else AdjustmentType.DAMAGE_WRITEOFF
            adj = StockAdjustment.objects.create(
                hospital=hospital,
                adjustment_number=ref_num,
                branch=batch.branch,
                location_name=batch.location_name,
                adjustment_type=adj_type,
                adjusted_by=staff,
                approved_by=staff,
                approved_at=timezone.now(),
                is_posted=True,
                reason=label_reason,
            )
            StockAdjustmentItem.objects.create(
                hospital=hospital,
                adjustment=adj,
                batch=batch,
                previous_stock=prev_stock,
                quantity_delta=-quantity,
                new_stock=batch.quantity_in_stock,
            )

        try:
            AuditLog.objects.create(
                actor_user_id=getattr(request.user, 'supabase_uid', None) or getattr(request.user, 'id', None),
                actor_email=getattr(request.user, 'email', ''),
                action='INVENTORY_RETURN_WRITEOFF',
                entity_type='MedicineBatch',
                entity_id=str(batch.id),
                branch=batch.branch,
                new_values={
                    'ref': ref_num,
                    'action_type': action_type,
                    'item': batch.medicine.brand_name,
                    'batch': batch.batch_number,
                    'quantity': quantity,
                    'remaining_stock': batch.quantity_in_stock,
                    'reason': label_reason,
                },
            )
        except Exception:
            pass

        return Response({
            'message': f"Recorded {action_type.replace('_', ' ').title()} for {quantity} x {batch.medicine.brand_name} (Ref: {ref_num}). Remaining batch stock: {batch.quantity_in_stock}.",
            'reference_number': ref_num,
            'remaining_stock': batch.quantity_in_stock,
            'total_value': str(total_val),
        }, status=status.HTTP_201_CREATED)



def _serialize_ward_request(wr, available_stock=None):
    if available_stock is None:
        available_stock = (
            MedicineBatch.objects.filter(medicine_id=wr.medicine_id, quantity_in_stock__gt=0)
            .aggregate(total=Sum('quantity_in_stock'))['total']
            or 0
        )
    return {
        'id': str(wr.id),
        'request_number': wr.request_number,
        'created_at': timezone.localtime(wr.created_at).strftime('%Y-%m-%d %H:%M') if wr.created_at else '',
        'requested_by_name': wr.requested_by.user_profile.full_name if (wr.requested_by and wr.requested_by.user_profile) else 'Staff',
        'requester_role': wr.requester_role or (wr.requested_by.user_profile.role.name if (wr.requested_by and wr.requested_by.user_profile and wr.requested_by.user_profile.role) else ''),
        'ward_or_department': wr.ward_or_department,
        'medicine_id': str(wr.medicine_id),
        'item_name': wr.medicine.brand_name if wr.medicine else 'Item',
        'available_stock': int(available_stock),
        'quantity_requested': wr.quantity_requested,
        'quantity_issued': wr.quantity_issued,
        'urgency': wr.urgency,
        'patient_id': str(wr.patient_id) if wr.patient_id else '',
        'patient_name': wr.patient.user_profile.full_name if (wr.patient and wr.patient.user_profile) else '',
        'patient_mrn': wr.patient.medical_record_number if wr.patient else '',
        'notes': wr.notes,
        'status': wr.status,
        'processed_by_name': wr.processed_by.user_profile.full_name if (wr.processed_by and wr.processed_by.user_profile) else '',
        'processed_at': timezone.localtime(wr.processed_at).strftime('%Y-%m-%d %H:%M') if wr.processed_at else '',
        'rejection_reason': wr.rejection_reason,
        'issue_reference': wr.issue_reference,
    }


class WardStockRequestListCreateView(views.APIView):
    """
    GET: List Ward / Staff stock requests (all hospital requests for Inventory/Admin, or own requests with ?mine=true).
    POST: Submit a new stock / medicine / consumable request from Nurse, Doctor, or Department Head.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    def get(self, request):
        _prof, staff, hospital, _branch, is_super = _resolve_hospital_and_branch(request, request.query_params.get('branch_id'))
        qs = WardStockRequest.objects.select_related(
            'medicine', 'requested_by__user_profile__role', 'processed_by__user_profile', 'patient__user_profile'
        ).order_by('-created_at')
        if not is_super and hospital:
            qs = qs.filter(Q(hospital=hospital) | Q(branch__hospital=hospital) | Q(hospital__isnull=True))
        if request.query_params.get('mine') == 'true' and staff:
            qs = qs.filter(requested_by=staff)
        status_filter = request.query_params.get('status')
        if status_filter and status_filter != 'ALL':
            qs = qs.filter(status=status_filter)

        return Response([_serialize_ward_request(wr) for wr in qs[:150]])

    @transaction.atomic
    def post(self, request):
        data = request.data
        user_prof, staff, hospital, branch, _is_super = _resolve_hospital_and_branch(request, data.get('branch_id'))
        if not staff:
            staff = StaffProfile.objects.first()

        medicine_id = data.get('medicine_id')
        try:
            qty = int(data.get('quantity_requested') or data.get('quantity') or 0)
        except Exception:
            return Response({'error': 'Invalid quantity requested.'}, status=status.HTTP_400_BAD_REQUEST)

        if not medicine_id or qty <= 0:
            return Response({'error': 'Medicine/Item and a positive quantity are required.'}, status=status.HTTP_400_BAD_REQUEST)

        medicine = Medicine.objects.filter(id=medicine_id).first()
        if not medicine:
            return Response({'error': 'Selected item was not found.'}, status=status.HTTP_404_NOT_FOUND)

        patient = None
        if data.get('patient_id'):
            patient = PatientProfile.objects.filter(id=data.get('patient_id')).first()

        role_name = ''
        if user_prof and user_prof.role:
            role_name = user_prof.role.name
        elif staff and staff.user_profile and staff.user_profile.role:
            role_name = staff.user_profile.role.name

        ward_or_dept = (data.get('ward_or_department') or '').strip() or (
            staff.department.name if (staff and getattr(staff, 'department', None)) else 'Clinical Ward'
        )
        urgency = (data.get('urgency') or 'ROUTINE').strip().upper()
        if urgency not in ('ROUTINE', 'URGENT', 'STAT'):
            urgency = 'ROUTINE'

        today = timezone.localdate()
        req_num = f"WREQ-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
        wr = WardStockRequest.objects.create(
            hospital=hospital,
            branch=branch,
            request_number=req_num,
            requested_by=staff,
            requester_role=role_name,
            ward_or_department=ward_or_dept,
            medicine=medicine,
            quantity_requested=qty,
            urgency=urgency,
            patient=patient,
            notes=(data.get('notes') or '').strip(),
            status=WardStockRequestStatus.PENDING,
        )

        return Response({
            'message': f"Stock request {req_num} sent to Inventory Manager ({medicine.brand_name} x{qty}).",
            'request': _serialize_ward_request(wr),
        }, status=status.HTTP_201_CREATED)


class WardStockRequestActionView(views.APIView):
    """
    POST /api/v1/pharmacy/inventory-hub/ward-requests/<uuid:pk>/action/
    Inventory Manager approves & issues stock (deducting FEFO batches, logging StockMovement,
    updating patient IPD invoice if patient-linked, and posting to GL) OR rejects the request.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    @transaction.atomic
    def post(self, request, pk):
        data = request.data
        _prof, staff, hospital, branch, _is_super = _resolve_hospital_and_branch(request)
        if not staff:
            staff = StaffProfile.objects.first()

        wr = WardStockRequest.objects.select_for_update(of=('self',)).select_related(
            'medicine', 'patient', 'branch', 'requested_by__user_profile'
        ).filter(id=pk).first()
        if not wr:
            return Response({'error': 'Stock request not found.'}, status=status.HTTP_404_NOT_FOUND)
        if wr.status != WardStockRequestStatus.PENDING:
            return Response({'error': f"This request is already {wr.status}."}, status=status.HTTP_400_BAD_REQUEST)

        action = (data.get('action') or '').strip().upper()
        if action == 'REJECT':
            wr.status = WardStockRequestStatus.REJECTED
            wr.rejection_reason = (data.get('rejection_reason') or 'Rejected by Inventory Manager').strip()
            wr.processed_by = staff
            wr.processed_at = timezone.now()
            wr.save(update_fields=['status', 'rejection_reason', 'processed_by', 'processed_at'])
            return Response({
                'message': f"Request {wr.request_number} rejected.",
                'request': _serialize_ward_request(wr),
            })

        if action != 'ISSUE':
            return Response({'error': 'Invalid action. Use ISSUE or REJECT.'}, status=status.HTTP_400_BAD_REQUEST)

        qty_to_issue = int(data.get('quantity_to_issue') or wr.quantity_requested)
        if qty_to_issue <= 0:
            return Response({'error': 'Issue quantity must be greater than zero.'}, status=status.HTTP_400_BAD_REQUEST)

        today = timezone.localdate()
        batches_qs = MedicineBatch.objects.select_for_update(of=('self',)).filter(
            medicine=wr.medicine,
            quantity_in_stock__gt=0,
            expiry_date__gte=today,
        ).order_by('expiry_date', 'created_at')
        branch_batches = list(batches_qs.filter(branch=wr.branch))
        batches = branch_batches if branch_batches else list(batches_qs)

        total_avail = sum(b.quantity_in_stock for b in batches)
        if total_avail < qty_to_issue:
            return Response(
                {'error': f"Insufficient stock for {wr.medicine.brand_name}. Available: {total_avail}, Requested: {qty_to_issue}."},
                status=status.HTTP_400_BAD_REQUEST,
            )

        ref_num = f"ISS-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
        remaining = qty_to_issue
        deducted_batches = []
        total_amount = Decimal('0.00')

        for batch in batches:
            if remaining <= 0:
                break
            take = min(batch.quantity_in_stock, remaining)
            prev = batch.quantity_in_stock
            batch.quantity_in_stock = prev - take
            batch.save(update_fields=['quantity_in_stock'])

            price = batch.unit_selling_price or batch.unit_purchase_cost or Decimal('0.00')
            line_total = Decimal(str(take)) * price
            total_amount += line_total
            deducted_batches.append((batch, take, price, line_total))

            StockMovement.objects.create(
                hospital=hospital or wr.hospital,
                branch=batch.branch,
                batch=batch,
                item_name=wr.medicine.brand_name,
                batch_reference=batch.batch_number,
                location_name=batch.location_name,
                movement_type=MovementType.IPD_ISSUE,
                quantity_delta=-take,
                previous_stock=prev,
                new_stock=batch.quantity_in_stock,
                unit_cost=price,
                total_cost=line_total,
                reference_document=ref_num,
                recorded_by=staff,
                remarks=f"Issued for {wr.request_number} ({wr.ward_or_department} - Req by {wr.requested_by.user_profile.full_name})",
            )
            remaining -= take

        # If linked to a Patient, attach to their active IPD Admission Invoice (or create Pharmacy/IPD Invoice + DispenseRecord)
        invoice_number = None
        if wr.patient:
            inv = None
            try:
                from apps.clinical.models import InpatientAdmission, AdmissionStatus
                active_adm = (
                    InpatientAdmission.objects.select_related('invoice')
                    .filter(
                        patient=wr.patient,
                        status__in=[AdmissionStatus.ADMITTED, AdmissionStatus.AWAITING_DISCHARGE],
                    )
                    .order_by('-admission_date')
                    .first()
                )
                if active_adm and active_adm.invoice and active_adm.invoice.status != InvoiceStatus.CANCELLED:
                    inv = active_adm.invoice
            except Exception:
                inv = None

            if inv is None:
                inv_num = f"INV-WRD-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
                inv = Invoice.objects.create(
                    hospital=hospital or wr.hospital,
                    invoice_number=inv_num,
                    patient=wr.patient,
                    branch=wr.branch,
                    encounter_type='IPD',
                    invoice_date=today,
                    subtotal=Decimal('0.00'),
                    total_amount=Decimal('0.00'),
                    balance_amount=Decimal('0.00'),
                    status=InvoiceStatus.ISSUED,
                    notes=f"Ward Stock Issue ({wr.request_number} / {ref_num})",
                )
            InvoiceItem.objects.create(
                invoice=inv,
                item_type=ChargeItemType.PHARMACY,
                description=f"Ward Medicine: {wr.medicine.brand_name} (Qty: {qty_to_issue}) [{wr.request_number}]",
                source_reference=f"WARD_REQ:{wr.id}",
                quantity=qty_to_issue,
                unit_price=total_amount / Decimal(str(qty_to_issue)),
                subtotal=total_amount,
            )
            inv.recalculate_totals()
            invoice_number = inv.invoice_number

            dr = DispenseRecord.objects.create(
                hospital=hospital or wr.hospital,
                dispense_number=ref_num,
                patient=wr.patient,
                pharmacist=staff,
                branch=wr.branch,
                dispensed_at=timezone.now(),
                total_amount=total_amount,
                payment_status='PENDING',
                invoice=inv,
                is_ipd_issue=True,
                ward_location=wr.ward_or_department,
            )
            for batch, take, price, line_total in deducted_batches:
                DispenseItem.objects.create(
                    hospital=hospital or wr.hospital,
                    dispense_record=dr,
                    batch=batch,
                    quantity=take,
                    unit_price=price,
                    unit_cost=batch.unit_purchase_cost or Decimal('0.00'),
                    subtotal=line_total,
                )

            if total_amount > Decimal('0.00'):
                try:
                    from apps.billing_finance.general_ledger_service import GeneralLedgerService
                    GeneralLedgerService.auto_post_module_event(
                        event_type='CREDIT_PATIENT_BILLING',
                        payload={
                            'source_id': ref_num,
                            'source_module': 'WARD_STOCK_ISSUE',
                            'encounter_type': 'IPD',
                            'amount': total_amount,
                            'reference': invoice_number or ref_num,
                            'narration': f"Ward stock issue {ref_num} ({wr.request_number}): {qty_to_issue} x {wr.medicine.brand_name}",
                            'branch_id': wr.branch.id if wr.branch else None,
                            'date': today,
                        },
                        staff_profile=staff,
                    )
                except Exception:
                    pass

        wr.status = WardStockRequestStatus.ISSUED
        wr.quantity_issued = qty_to_issue
        wr.processed_by = staff
        wr.processed_at = timezone.now()
        wr.issue_reference = ref_num
        wr.save(update_fields=['status', 'quantity_issued', 'processed_by', 'processed_at', 'issue_reference'])

        return Response({
            'message': f"Issued {qty_to_issue} x {wr.medicine.brand_name} for {wr.request_number} (Ref: {ref_num}).",
            'issue_reference': ref_num,
            'invoice_number': invoice_number,
            'request': _serialize_ward_request(wr),
        })
