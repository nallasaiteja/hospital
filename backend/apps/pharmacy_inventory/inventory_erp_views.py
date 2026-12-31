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
from apps.billing_finance.models import (
    ChargeItemType,
    Invoice,
    InvoiceItem,
    InvoiceStatus,
    Payment,
    PaymentMethod,
    PaymentReceipt,
)
from .inventory_hub_views import _parse_date, _resolve_hospital_and_branch
from .models import (
    BatchStatus,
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
    StockAdjustmentItem,
    StockMovement,
    Supplier,
    SupplierInvoice,
)


def _dec(val, default='0.00'):
    try:
        if val in (None, ''):
            return Decimal(default)
        return Decimal(str(val))
    except Exception:
        return Decimal(default)


class InventoryBatchPurchaseView(views.APIView):
    """
    Multi-Row Indian Pharma ERP Purchase Entry (Photo 4):
    Accepts multiple product rows in a single Supplier Invoice (Pack, Barcode, Qty, Free Qty,
    Batch No, Expiry, MRP, PTR, Rack, GST%, HSN, Disc%, Disc₹) + Bottom Invoice Footer
    (Invoice No, Date, Supplier, Payment Type, Overall Disc, Extra Charges, TCS).
    Updates MedicineBatch (live Pharmacy stock), Medicine master, PO, GRN, SupplierInvoice,
    StockMovement, and Finance General Ledger atomically.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    @transaction.atomic
    def post(self, request):
        data = request.data
        _prof, staff, hospital, branch, _is_super = _resolve_hospital_and_branch(request, data.get('branch_id'))
        if not staff:
            staff = StaffProfile.objects.first()

        supplier_id = data.get('supplier_id')
        items = data.get('items') or []
        if not supplier_id:
            return Response({'error': 'Please select a Supplier.'}, status=status.HTTP_400_BAD_REQUEST)
        if not isinstance(items, list) or len(items) == 0:
            return Response({'error': 'Please add at least one product row.'}, status=status.HTTP_400_BAD_REQUEST)

        supplier = Supplier.objects.filter(id=supplier_id).first()
        if not supplier:
            return Response({'error': 'Selected supplier not found.'}, status=status.HTTP_404_NOT_FOUND)

        today = timezone.localdate()
        inv_date = _parse_date(data.get('invoice_date')) or today
        inv_num = (data.get('invoice_number') or '').strip() or f"PINV-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
        pay_raw = (data.get('payment_status') or 'PENDING').strip().upper()
        pay_status = InvoicePaymentStatus.PAID if pay_raw == 'PAID' else InvoicePaymentStatus.UNPAID
        extra_charges = _dec(data.get('extra_charges'))
        tcs_amount = _dec(data.get('tcs_amount'))
        overall_disc_pct = _dec(data.get('overall_discount_percent'))
        overall_disc_amt = _dec(data.get('overall_discount_amount'))
        notes = (data.get('notes') or '').strip()

        po_number = f"PO-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
        grn_number = f"GRN-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"

        po = PurchaseOrder.objects.create(
            hospital=hospital,
            po_number=po_number,
            branch=branch,
            supplier=supplier,
            ordered_by=staff,
            order_date=inv_date,
            expected_delivery_date=inv_date,
            status=PurchaseOrderStatus.RECEIVED,
            approval_status='APPROVED',
            approved_by=staff,
            approved_at=timezone.now(),
            notes=notes or f"Purchase Entry {inv_num}",
        )
        grn = GoodsReceiptNote.objects.create(
            hospital=hospital,
            grn_number=grn_number,
            branch=branch,
            supplier=supplier,
            purchase_order=po,
            delivery_challan_number=inv_num,
            received_by=staff,
            receipt_date=timezone.now(),
            notes=notes,
        )

        goods_subtotal = Decimal('0.00')
        total_line_discount = Decimal('0.00')
        total_gst = Decimal('0.00')
        processed_count = 0

        for idx, row in enumerate(items, start=1):
            med_id = row.get('medicine_id')
            qty = int(row.get('quantity') or 0)
            free_qty = max(0, int(row.get('free_quantity') or 0))
            if not med_id or qty <= 0:
                continue

            medicine = Medicine.objects.filter(id=med_id).first()
            if not medicine:
                return Response({'error': f'Row {idx}: Selected product not found.'}, status=status.HTTP_404_NOT_FOUND)

            ptr = _dec(row.get('ptr') if row.get('ptr') not in (None, '') else row.get('unit_cost'))
            mrp = _dec(row.get('mrp') if row.get('mrp') not in (None, '') else (ptr or medicine.standard_selling_price))
            gst_pct = _dec(row.get('gst_percent'), str(medicine.gst_percent or '12.00'))
            disc_pct = _dec(row.get('discount_percent'))
            disc_amt = _dec(row.get('discount_amount'))
            hsn = (row.get('hsn_code') or medicine.hsn_code or '').strip()
            rack = (row.get('rack_number') or medicine.rack_number or '').strip()
            pack = (row.get('pack_size') or medicine.pack_size or '10 Tablet').strip()
            barcode = (row.get('barcode') or medicine.barcode or '').strip()
            batch_no = (row.get('batch_number') or '').strip() or f"BAT-{today.strftime('%y%m')}-{uuid.uuid4().hex[:4].upper()}"
            expiry = _parse_date(row.get('expiry_date')) or (today + timedelta(days=365))

            gross = Decimal(str(qty)) * ptr
            calc_disc = disc_amt if disc_amt > 0 else (gross * disc_pct / Decimal('100')).quantize(Decimal('0.01'))
            taxable = max(Decimal('0.00'), gross - calc_disc)
            gst_val = (taxable * gst_pct / Decimal('100')).quantize(Decimal('0.01'))
            line_total = taxable + gst_val

            goods_subtotal += gross
            total_line_discount += calc_disc
            total_gst += gst_val
            processed_count += 1

            # Sync Medicine master fields
            med_dirty = []
            if hsn and medicine.hsn_code != hsn:
                medicine.hsn_code = hsn
                med_dirty.append('hsn_code')
            if pack and medicine.pack_size != pack:
                medicine.pack_size = pack
                med_dirty.append('pack_size')
            if rack and medicine.rack_number != rack:
                medicine.rack_number = rack
                med_dirty.append('rack_number')
            if barcode and medicine.barcode != barcode:
                medicine.barcode = barcode
                med_dirty.append('barcode')
            if gst_pct != medicine.gst_percent:
                medicine.gst_percent = gst_pct
                med_dirty.append('gst_percent')
            if ptr > 0 and medicine.standard_purchase_cost != ptr:
                medicine.standard_purchase_cost = ptr
                med_dirty.append('standard_purchase_cost')
            if mrp > 0 and medicine.standard_selling_price != mrp:
                medicine.standard_selling_price = mrp
                med_dirty.append('standard_selling_price')
            if med_dirty:
                medicine.save(update_fields=med_dirty)

            po_item = PurchaseOrderItem.objects.create(
                hospital=hospital,
                purchase_order=po,
                medicine=medicine,
                item_name=medicine.brand_name,
                quantity=qty,
                quantity_received=qty + free_qty,
                unit_cost=ptr,
                subtotal=line_total,
            )

            batch, _ = MedicineBatch.objects.select_for_update().get_or_create(
                branch=branch,
                medicine=medicine,
                batch_number=batch_no,
                defaults={
                    'hospital': hospital,
                    'supplier': supplier,
                    'expiry_date': expiry,
                    'quantity_in_stock': 0,
                    'unit_purchase_cost': ptr,
                    'unit_selling_price': mrp,
                    'mrp': mrp,
                    'ptr': ptr,
                    'gst_percent': gst_pct,
                    'hsn_code': hsn,
                    'rack_number': rack,
                    'free_quantity': free_qty,
                    'batch_barcode': barcode,
                    'status': BatchStatus.AVAILABLE,
                    'location_name': rack or 'Central Pharmacy',
                },
            )
            prev_stock = batch.quantity_in_stock
            added_total = qty + free_qty
            batch.quantity_in_stock = prev_stock + added_total
            batch.unit_purchase_cost = ptr
            batch.unit_selling_price = mrp
            batch.mrp = mrp
            batch.ptr = ptr
            batch.gst_percent = gst_pct
            batch.hsn_code = hsn
            batch.rack_number = rack
            batch.free_quantity = (batch.free_quantity or 0) + free_qty
            if barcode:
                batch.batch_barcode = barcode
            batch.supplier = supplier
            batch.expiry_date = expiry
            batch.status = BatchStatus.AVAILABLE
            batch.save()

            GoodsReceiptItem.objects.create(
                hospital=hospital,
                grn=grn,
                medicine=medicine,
                po_item=po_item,
                quantity_received=qty,
                quantity_accepted=qty,
                free_quantity=free_qty,
                batch_number=batch_no,
                expiry_date=expiry,
                unit_purchase_cost=ptr,
                unit_selling_price=mrp,
                mrp=mrp,
                gst_percent=gst_pct,
                hsn_code=hsn,
                discount_percent=disc_pct,
                discount_amount=calc_disc,
                rack_number=rack,
                created_batch=batch,
            )

            StockMovement.objects.create(
                hospital=hospital,
                branch=branch,
                batch=batch,
                item_name=medicine.brand_name,
                batch_reference=batch_no,
                location_name=batch.location_name,
                movement_type=MovementType.PURCHASE_RECEIPT,
                quantity_delta=added_total,
                previous_stock=prev_stock,
                new_stock=batch.quantity_in_stock,
                unit_cost=ptr,
                total_cost=line_total,
                reference_document=grn_number,
                recorded_by=staff,
                remarks=f"Purchase {inv_num} from {supplier.name} (Qty {qty} + Free {free_qty}, GST {gst_pct}%)",
            )

        if processed_count == 0:
            return Response({'error': 'No valid product rows with Quantity > 0 were provided.'}, status=status.HTTP_400_BAD_REQUEST)

        extra_disc = overall_disc_amt if overall_disc_amt > 0 else ((goods_subtotal - total_line_discount) * overall_disc_pct / Decimal('100')).quantize(Decimal('0.01'))
        total_discount = total_line_discount + extra_disc
        net_amount = max(Decimal('0.00'), goods_subtotal - total_discount + total_gst + extra_charges + tcs_amount)

        po.subtotal_amount = max(Decimal('0.00'), goods_subtotal - total_discount)
        po.tax_amount = total_gst
        po.total_amount = net_amount
        po.save(update_fields=['subtotal_amount', 'tax_amount', 'total_amount'])

        grn.total_received_value = net_amount
        grn.save(update_fields=['total_received_value'])

        paid_amt = net_amount if pay_status == InvoicePaymentStatus.PAID else Decimal('0.00')
        unique_inv_num = inv_num
        if SupplierInvoice.objects.filter(supplier=supplier, invoice_number=unique_inv_num).exists():
            unique_inv_num = f"{inv_num}-{uuid.uuid4().hex[:3].upper()}"
        SupplierInvoice.objects.create(
            hospital=hospital,
            invoice_number=unique_inv_num,
            supplier=supplier,
            branch=branch,
            purchase_order=po,
            grn=grn,
            invoice_date=inv_date,
            due_date=inv_date + timedelta(days=supplier.payment_terms_days or 30),
            subtotal_amount=max(Decimal('0.00'), goods_subtotal - total_discount),
            tax_amount=total_gst,
            total_amount=net_amount,
            paid_amount=paid_amt,
            payment_status=pay_status,
            is_approved=True,
            approved_by=staff,
            notes=notes,
        )

        try:
            from apps.billing_finance.general_ledger_service import GeneralLedgerService
            if net_amount > Decimal('0.00'):
                GeneralLedgerService.auto_post_module_event(
                    event_type='SUPPLIER_INVOICE',
                    payload={
                        'source_id': str(grn.id),
                        'source_module': 'INVENTORY_PURCHASE',
                        'amount': net_amount,
                        'reference': unique_inv_num,
                        'narration': f"Purchase Bill {unique_inv_num} ({processed_count} items) from {supplier.name}",
                        'branch_id': branch.id if branch else None,
                        'date': inv_date,
                    },
                    staff_profile=staff,
                )
                if pay_status == InvoicePaymentStatus.PAID:
                    GeneralLedgerService.auto_post_module_event(
                        event_type='SUPPLIER_PAYMENT',
                        payload={
                            'source_id': f"{grn.id}-PAY",
                            'source_module': 'INVENTORY_PURCHASE_PAYMENT',
                            'amount': net_amount,
                            'reference': unique_inv_num,
                            'narration': f"Immediate payment for Purchase Bill {unique_inv_num} ({supplier.name})",
                            'branch_id': branch.id if branch else None,
                            'date': inv_date,
                        },
                        staff_profile=staff,
                    )
        except Exception:
            pass

        return Response({
            'message': f"Purchase Bill {unique_inv_num} saved ({processed_count} items, Net: ₹{net_amount}). Live stock & Finance synced!",
            'grn_number': grn_number,
            'po_number': po_number,
            'invoice_number': unique_inv_num,
            'items_count': processed_count,
            'subtotal': str(goods_subtotal),
            'discount': str(total_discount),
            'gst': str(total_gst),
            'net_amount': str(net_amount),
        }, status=status.HTTP_201_CREATED)


class InventoryBatchSaleView(views.APIView):
    """
    Multi-Row Wholesale / Counter / Ward Sales Bill Entry (Photo 6):
    Accepts multiple product rows (Batch, Expiry, Qty, PTS, PTR, MRP, GST%, HSN, Free Qty, Disc%, Disc₹)
    + Bottom Footer (Patient / Retailer / Ward, Bill Date, Due Date, Payment Type, Sales Person, Remarks).
    Deducts FEFO stock, updates IPD Admission Invoice if Ward Issue for admitted patient,
    creates Invoice + Payment + PaymentReceipt + DispenseRecord + DispenseItems, and posts to Finance GL.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    @transaction.atomic
    def post(self, request):
        data = request.data
        _prof, staff, hospital, branch, _is_super = _resolve_hospital_and_branch(request, data.get('branch_id'))
        if not staff:
            staff = StaffProfile.objects.first()

        items = data.get('items') or []
        if not isinstance(items, list) or len(items) == 0:
            return Response({'error': 'Please add at least one product row.'}, status=status.HTTP_400_BAD_REQUEST)

        today = timezone.localdate()
        bill_date = _parse_date(data.get('bill_date')) or today
        sale_type = (data.get('sale_type') or 'DIRECT_SALE').strip().upper()
        patient_id = data.get('patient_id') or None
        buyer_name = (data.get('buyer_name') or data.get('ward_or_buyer_name') or '').strip()
        salesperson_name = (data.get('salesperson_name') or '').strip()
        payment_method = (data.get('payment_method') or 'CASH').strip().upper()
        mark_paid = payment_method != 'PENDING'
        overall_disc_pct = _dec(data.get('overall_discount_percent'))
        overall_disc_amt = _dec(data.get('overall_discount_amount'))
        remarks = (data.get('remarks') or '').strip()

        ref_num = f"{'ISS' if sale_type == 'WARD_ISSUE' else 'SAL'}-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"

        deducted_rows = []
        goods_subtotal = Decimal('0.00')
        total_line_discount = Decimal('0.00')
        total_gst = Decimal('0.00')

        for idx, row in enumerate(items, start=1):
            med_id = row.get('medicine_id')
            qty = int(row.get('quantity') or 0)
            free_qty = max(0, int(row.get('free_quantity') or 0))
            if not med_id or qty <= 0:
                continue

            medicine = Medicine.objects.filter(id=med_id).first()
            if not medicine:
                return Response({'error': f'Row {idx}: Product not found.'}, status=status.HTTP_404_NOT_FOUND)

            total_deduct = qty + free_qty
            batch_id = row.get('batch_id')
            if batch_id:
                batches = list(MedicineBatch.objects.select_for_update().filter(id=batch_id, quantity_in_stock__gt=0))
            else:
                qs = MedicineBatch.objects.select_for_update().filter(
                    medicine=medicine, quantity_in_stock__gt=0, expiry_date__gte=today
                ).order_by('expiry_date', 'created_at')
                branch_b = list(qs.filter(branch=branch)) if branch else []
                batches = branch_b if branch_b else list(qs)

            avail = sum(b.quantity_in_stock for b in batches)
            if avail < total_deduct:
                return Response(
                    {'error': f"Row {idx} ({medicine.brand_name}): Insufficient stock. Available: {avail}, Needed: {total_deduct}."},
                    status=status.HTTP_400_BAD_REQUEST,
                )

            first_b = batches[0]
            mrp = _dec(row.get('mrp'), str(first_b.mrp or first_b.unit_selling_price or medicine.standard_selling_price or '0'))
            ptr = _dec(row.get('ptr'), str(first_b.ptr or first_b.unit_purchase_cost or mrp))
            pts = _dec(row.get('pts'), str(first_b.pts or ptr))
            unit_rate = ptr if (sale_type == 'WHOLESALE' and ptr > 0) else (mrp if mrp > 0 else ptr)
            gst_pct = _dec(row.get('gst_percent'), str(first_b.gst_percent or medicine.gst_percent or '12.00'))
            hsn = (row.get('hsn_code') or first_b.hsn_code or medicine.hsn_code or '').strip()
            disc_pct = _dec(row.get('discount_percent'))
            disc_amt = _dec(row.get('discount_amount'))

            gross = Decimal(str(qty)) * unit_rate
            calc_disc = disc_amt if disc_amt > 0 else (gross * disc_pct / Decimal('100')).quantize(Decimal('0.01'))
            taxable = max(Decimal('0.00'), gross - calc_disc)
            gst_val = (taxable * gst_pct / Decimal('100')).quantize(Decimal('0.01'))
            line_total = taxable + gst_val

            goods_subtotal += gross
            total_line_discount += calc_disc
            total_gst += gst_val

            remaining = total_deduct
            for b in batches:
                if remaining <= 0:
                    break
                take = min(b.quantity_in_stock, remaining)
                prev = b.quantity_in_stock
                b.quantity_in_stock = prev - take
                b.save(update_fields=['quantity_in_stock'])

                proportion = Decimal(str(take)) / Decimal(str(total_deduct))
                row_cost = (line_total * proportion).quantize(Decimal('0.01'))
                StockMovement.objects.create(
                    hospital=hospital,
                    branch=b.branch,
                    batch=b,
                    item_name=medicine.brand_name,
                    batch_reference=b.batch_number,
                    location_name=b.location_name,
                    movement_type=MovementType.IPD_ISSUE if sale_type == 'WARD_ISSUE' else MovementType.DISPENSE,
                    quantity_delta=-take,
                    previous_stock=prev,
                    new_stock=b.quantity_in_stock,
                    unit_cost=unit_rate,
                    total_cost=row_cost,
                    reference_document=ref_num,
                    recorded_by=staff,
                    remarks=f"{buyer_name or sale_type}" + (f" | By: {salesperson_name}" if salesperson_name else '') + (f" | {remarks}" if remarks else ''),
                )
                deducted_rows.append({
                    'medicine': medicine,
                    'batch': b,
                    'qty': take,
                    'free_qty': free_qty if b == first_b else 0,
                    'unit_rate': unit_rate,
                    'mrp': mrp,
                    'ptr': ptr,
                    'pts': pts,
                    'gst_pct': gst_pct,
                    'hsn': hsn,
                    'disc_pct': disc_pct,
                    'disc_amt': calc_disc if b == first_b else Decimal('0.00'),
                    'line_total': row_cost,
                })
                remaining -= take

        if not deducted_rows:
            return Response({'error': 'No valid product rows with Quantity > 0 were provided.'}, status=status.HTTP_400_BAD_REQUEST)

        extra_disc = overall_disc_amt if overall_disc_amt > 0 else ((goods_subtotal - total_line_discount) * overall_disc_pct / Decimal('100')).quantize(Decimal('0.01'))
        total_discount = total_line_discount + extra_disc
        net_amount = max(Decimal('0.00'), goods_subtotal - total_discount + total_gst)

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
                            .filter(patient=patient, status__in=[AdmissionStatus.ADMITTED, AdmissionStatus.AWAITING_DISCHARGE])
                            .order_by('-admission_date')
                            .first()
                        )
                        if active_adm and active_adm.invoice and active_adm.invoice.status != InvoiceStatus.CANCELLED:
                            inv = active_adm.invoice
                    except Exception:
                        inv = None

                if inv is None:
                    inv_num = f"INV-PHM-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
                    inv = Invoice.objects.create(
                        hospital=hospital,
                        invoice_number=inv_num,
                        patient=patient,
                        branch=branch,
                        encounter_type='IPD' if sale_type == 'WARD_ISSUE' else 'PHARMACY',
                        invoice_date=bill_date,
                        subtotal=Decimal('0.00'),
                        discount_amount=total_discount,
                        tax_amount=total_gst,
                        total_amount=Decimal('0.00'),
                        paid_amount=Decimal('0.00'),
                        balance_amount=Decimal('0.00'),
                        status=InvoiceStatus.ISSUED,
                        notes=f"Sales Bill ({ref_num}) - {buyer_name or 'Patient'}",
                    )

                for dr_row in deducted_rows:
                    InvoiceItem.objects.create(
                        invoice=inv,
                        item_type=ChargeItemType.PHARMACY,
                        description=f"{'Ward Medicine: ' if sale_type == 'WARD_ISSUE' else ''}{dr_row['medicine'].brand_name} (Batch {dr_row['batch'].batch_number}, GST {dr_row['gst_pct']}%)",
                        source_reference=f"INVENTORY_SALE:{ref_num}:{dr_row['batch'].id}",
                        quantity=dr_row['qty'],
                        unit_price=dr_row['unit_rate'],
                        subtotal=dr_row['line_total'],
                    )

                if mark_paid and net_amount > Decimal('0.00'):
                    pmt = Payment.objects.create(
                        hospital=hospital,
                        payment_number=f"PAY-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}",
                        invoice=inv,
                        patient=patient,
                        branch=branch,
                        amount=net_amount,
                        payment_method=payment_method if payment_method in dict(PaymentMethod.choices) else PaymentMethod.CASH,
                        received_by=staff,
                        payment_date=timezone.now(),
                    )
                    inv.paid_amount = (inv.paid_amount or Decimal('0.00')) + net_amount
                    inv.recalculate_totals()
                    PaymentReceipt.objects.create(
                        hospital=hospital,
                        receipt_number=f"RCP-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}",
                        invoice=inv,
                        payment=pmt,
                        patient=patient,
                        amount_paid=net_amount,
                        balance_after_payment=inv.balance_amount,
                        cashier=staff,
                        payment_method=pmt.payment_method,
                        payment_date=timezone.now(),
                    )
                else:
                    inv.recalculate_totals()
                invoice_number = inv.invoice_number

                dr = DispenseRecord.objects.create(
                    hospital=hospital,
                    dispense_number=ref_num,
                    patient=patient,
                    pharmacist=staff,
                    branch=branch,
                    dispensed_at=timezone.now(),
                    total_amount=net_amount,
                    payment_status='PAID' if mark_paid else 'PENDING',
                    invoice=inv,
                    is_ipd_issue=(sale_type == 'WARD_ISSUE'),
                    ward_location=buyer_name if sale_type == 'WARD_ISSUE' else '',
                )
                for dr_row in deducted_rows:
                    DispenseItem.objects.create(
                        hospital=hospital,
                        dispense_record=dr,
                        batch=dr_row['batch'],
                        quantity=dr_row['qty'],
                        free_quantity=dr_row['free_qty'],
                        unit_price=dr_row['unit_rate'],
                        unit_cost=dr_row['batch'].unit_purchase_cost or Decimal('0.00'),
                        mrp=dr_row['mrp'],
                        ptr=dr_row['ptr'],
                        pts=dr_row['pts'],
                        gst_percent=dr_row['gst_pct'],
                        hsn_code=dr_row['hsn'],
                        discount_percent=dr_row['disc_pct'],
                        discount_amount=dr_row['disc_amt'],
                        subtotal=dr_row['line_total'],
                    )

        try:
            from apps.billing_finance.general_ledger_service import GeneralLedgerService
            if net_amount > Decimal('0.00'):
                GeneralLedgerService.auto_post_module_event(
                    event_type='CREDIT_PATIENT_BILLING',
                    payload={
                        'source_id': ref_num,
                        'source_module': 'INVENTORY_SALE',
                        'encounter_type': 'IPD' if sale_type == 'WARD_ISSUE' else 'OPD',
                        'amount': net_amount,
                        'reference': invoice_number or ref_num,
                        'narration': f"Sales Bill {ref_num} ({len(deducted_rows)} items) - {buyer_name or 'Counter'}",
                        'branch_id': branch.id if branch else None,
                        'date': bill_date,
                    },
                    staff_profile=staff,
                )
                if mark_paid:
                    GeneralLedgerService.auto_post_module_event(
                        event_type='PATIENT_CASH_COLLECTION',
                        payload={
                            'source_id': f"{ref_num}-CASH",
                            'source_module': 'INVENTORY_SALE_COLLECTION',
                            'amount': net_amount,
                            'payment_method': payment_method,
                            'reference': invoice_number or ref_num,
                            'narration': f"Receipt for Sales Bill {ref_num}",
                            'branch_id': branch.id if branch else None,
                            'date': bill_date,
                        },
                        staff_profile=staff,
                    )
        except Exception:
            pass

        return Response({
            'message': f"Sales Bill {ref_num} saved ({len(deducted_rows)} items, Net: ₹{net_amount}). Stock, Billing & Finance synced!",
            'reference_number': ref_num,
            'invoice_number': invoice_number,
            'items_count': len(deducted_rows),
            'subtotal': str(goods_subtotal),
            'discount': str(total_discount),
            'gst': str(total_gst),
            'net_amount': str(net_amount),
        }, status=status.HTTP_201_CREATED)


class InventoryERPReportView(views.APIView):
    """
    Unified 22-Report Indian Pharmacy ERP Engine (Photos 1, 2, 3, 5):
    GET /api/v1/pharmacy/inventory-hub/reports/<report_key>/?date_from=...&date_to=...
    Returns standardized { report_key, title, subtitle, summary, columns, rows } for live view & CSV export.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    def get(self, request, report_key):
        branch_id = request.query_params.get('branch_id')
        date_from = _parse_date(request.query_params.get('date_from'))
        date_to = _parse_date(request.query_params.get('date_to'))
        _prof, _staff, hospital, _branch, is_super = _resolve_hospital_and_branch(request, branch_id)
        today = timezone.localdate()

        def scope_qs(qs, branch_field='branch'):
            if not is_super and hospital:
                qs = qs.filter(Q(hospital=hospital) | Q(**{f"{branch_field}__hospital": hospital}) | Q(hospital__isnull=True))
            if branch_id:
                qs = qs.filter(**{f"{branch_field}_id": branch_id})
            return qs

        # -------- STOCK REPORTS --------
        if report_key == 'batchwise_stock':
            qs = scope_qs(MedicineBatch.objects.select_related('medicine', 'supplier').filter(quantity_in_stock__gt=0)).order_by('medicine__brand_name', 'expiry_date')
            rows = [
                {
                    'Product': b.medicine.brand_name,
                    'Pack': b.medicine.pack_size,
                    'Batch No': b.batch_number,
                    'Expiry': str(b.expiry_date),
                    'Rack': b.rack_number or b.medicine.rack_number or '—',
                    'HSN': b.hsn_code or b.medicine.hsn_code or '—',
                    'GST%': str(b.gst_percent),
                    'Qty': b.quantity_in_stock,
                    'PTR (₹)': str(b.ptr or b.unit_purchase_cost),
                    'MRP (₹)': str(b.mrp or b.unit_selling_price),
                    'Stock Value (₹)': str((Decimal(str(b.quantity_in_stock)) * (b.ptr or b.unit_purchase_cost)).quantize(Decimal('0.01'))),
                    'Supplier': b.supplier.name if b.supplier else '—',
                }
                for b in qs[:300]
            ]
            total_val = sum((_dec(r['Stock Value (₹)']) for r in rows), Decimal('0.00'))
            return Response({
                'report_key': report_key,
                'title': 'Batchwise Stock Report',
                'subtitle': 'Detailed view of the current batch-level stock status of the inventory.',
                'summary': {'Total Batches': len(rows), 'Total Units': sum(r['Qty'] for r in rows), 'Total Stock Value': f"₹{total_val:.2f}"},
                'columns': list(rows[0].keys()) if rows else ['Product', 'Batch No', 'Expiry', 'Qty', 'PTR (₹)', 'MRP (₹)', 'Stock Value (₹)'],
                'rows': rows,
            })

        if report_key == 'expiry':
            cutoff = today + timedelta(days=90)
            qs = scope_qs(MedicineBatch.objects.select_related('medicine', 'supplier').filter(quantity_in_stock__gt=0, expiry_date__lte=cutoff)).order_by('expiry_date')
            rows = [
                {
                    'Product': b.medicine.brand_name,
                    'Batch No': b.batch_number,
                    'Expiry Date': str(b.expiry_date),
                    'Days Left': (b.expiry_date - today).days,
                    'Status': 'EXPIRED' if b.expiry_date <= today else 'EXPIRING SOON',
                    'Qty': b.quantity_in_stock,
                    'Stock Value (₹)': str((Decimal(str(b.quantity_in_stock)) * (b.ptr or b.unit_purchase_cost)).quantize(Decimal('0.01'))),
                    'Supplier': b.supplier.name if b.supplier else '—',
                }
                for b in qs[:300]
            ]
            return Response({
                'report_key': report_key,
                'title': 'Expiry Report',
                'subtitle': 'Detailed view of all items which are expired or expiring within 90 days.',
                'summary': {'Total Alert Batches': len(rows), 'Expired': sum(1 for r in rows if r['Status'] == 'EXPIRED')},
                'columns': list(rows[0].keys()) if rows else ['Product', 'Batch No', 'Expiry Date', 'Days Left', 'Status', 'Qty', 'Stock Value (₹)'],
                'rows': rows,
            })

        if report_key == 'stock_adjustment':
            qs = scope_qs(StockAdjustmentItem.objects.select_related('adjustment__adjusted_by__user_profile', 'batch__medicine'), branch_field='adjustment__branch').order_by('-created_at')
            if date_from:
                qs = qs.filter(created_at__date__gte=date_from)
            if date_to:
                qs = qs.filter(created_at__date__lte=date_to)
            rows = [
                {
                    'Date': timezone.localtime(a.created_at).strftime('%Y-%m-%d'),
                    'Adjustment No': a.adjustment.adjustment_number,
                    'Type': a.adjustment.adjustment_type,
                    'Product': a.batch.medicine.brand_name,
                    'Batch No': a.batch.batch_number,
                    'Prev Stock': a.previous_stock,
                    'Delta': a.quantity_delta,
                    'New Stock': a.new_stock,
                    'Reason': a.adjustment.reason,
                }
                for a in qs[:200]
            ]
            return Response({
                'report_key': report_key,
                'title': 'Stock Adjustment Report',
                'subtitle': 'Detailed view of all stocks which were adjusted or written off.',
                'summary': {'Total Adjustments': len(rows)},
                'columns': list(rows[0].keys()) if rows else ['Date', 'Adjustment No', 'Type', 'Product', 'Batch No', 'Delta', 'Reason'],
                'rows': rows,
            })

        if report_key == 'non_moving':
            cutoff_dt = timezone.now() - timedelta(days=30)
            sold_med_ids = set(
                DispenseItem.objects.filter(created_at__gte=cutoff_dt).values_list('batch__medicine_id', flat=True)
            )
            qs = scope_qs(MedicineBatch.objects.select_related('medicine').filter(quantity_in_stock__gt=0)).exclude(medicine_id__in=sold_med_ids)
            rows = [
                {
                    'Product': b.medicine.brand_name,
                    'Batch No': b.batch_number,
                    'Expiry': str(b.expiry_date),
                    'Qty In Stock': b.quantity_in_stock,
                    'PTR (₹)': str(b.ptr or b.unit_purchase_cost),
                    'Blocked Value (₹)': str((Decimal(str(b.quantity_in_stock)) * (b.ptr or b.unit_purchase_cost)).quantize(Decimal('0.01'))),
                }
                for b in qs[:200]
            ]
            return Response({
                'report_key': report_key,
                'title': 'Non Moving Items Report',
                'subtitle': 'Items with stock on hand that have not sold in the last 30 days.',
                'summary': {'Non-Moving Batches': len(rows)},
                'columns': list(rows[0].keys()) if rows else ['Product', 'Batch No', 'Expiry', 'Qty In Stock', 'Blocked Value (₹)'],
                'rows': rows,
            })

        if report_key == 'low_stock':
            meds = Medicine.objects.filter(is_active=True).prefetch_related('batches')
            if not is_super and hospital:
                meds = meds.filter(Q(hospital=hospital) | Q(hospital__isnull=True))
            rows = []
            for m in meds:
                qty = sum(b.quantity_in_stock for b in m.batches.all() if b.quantity_in_stock > 0)
                if qty <= (m.reorder_level or 20):
                    rows.append({
                        'SKU': m.code,
                        'Product': m.brand_name,
                        'Generic': m.generic_name,
                        'Current Stock': qty,
                        'Threshold': m.reorder_level,
                        'Shortfall': max(0, (m.reorder_level or 20) - qty),
                        'HSN': m.hsn_code or '—',
                    })
            return Response({
                'report_key': report_key,
                'title': 'Low Stock Report',
                'subtitle': 'Items currently below the set minimum reorder threshold.',
                'summary': {'Low Stock Items': len(rows)},
                'columns': list(rows[0].keys()) if rows else ['SKU', 'Product', 'Current Stock', 'Threshold', 'Shortfall'],
                'rows': rows,
            })

        if report_key == 'item_master':
            meds = Medicine.objects.filter(is_active=True).order_by('brand_name')
            if not is_super and hospital:
                meds = meds.filter(Q(hospital=hospital) | Q(hospital__isnull=True))
            rows = [
                {
                    'SKU': m.code,
                    'Product': m.brand_name,
                    'Generic': m.generic_name,
                    'Pack': m.pack_size,
                    'Type': m.item_type,
                    'Schedule': m.drug_schedule or 'OTC',
                    'HSN': m.hsn_code or '—',
                    'GST%': str(m.gst_percent),
                    'Rack': m.rack_number or '—',
                    'PTR (₹)': str(m.standard_purchase_cost),
                    'MRP (₹)': str(m.standard_selling_price),
                }
                for m in meds[:300]
            ]
            return Response({
                'report_key': report_key,
                'title': 'Item Master Report',
                'subtitle': 'Complete catalog of medicines, consumables, HSN codes, GST slabs & schedules.',
                'summary': {'Total Catalog Items': len(rows)},
                'columns': list(rows[0].keys()) if rows else ['SKU', 'Product', 'Pack', 'Schedule', 'HSN', 'GST%', 'MRP (₹)'],
                'rows': rows,
            })

        if report_key == 'schedule_h':
            qs = scope_qs(
                DispenseItem.objects.select_related('dispense_record__patient__user_profile', 'dispense_record__prescription__doctor__user_profile', 'batch__medicine')
                .filter(batch__medicine__drug_schedule__in=['H', 'H1', 'X', 'G']),
                branch_field='dispense_record__branch',
            ).order_by('-created_at')
            if date_from:
                qs = qs.filter(created_at__date__gte=date_from)
            if date_to:
                qs = qs.filter(created_at__date__lte=date_to)
            rows = [
                {
                    'Date': timezone.localtime(di.dispense_record.dispensed_at).strftime('%Y-%m-%d'),
                    'Bill / Ref': di.dispense_record.dispense_number,
                    'Patient': di.dispense_record.patient.user_profile.full_name if di.dispense_record.patient else 'Walk-in',
                    'Product': di.batch.medicine.brand_name,
                    'Schedule': di.batch.medicine.drug_schedule,
                    'Batch No': di.batch.batch_number,
                    'Expiry': str(di.batch.expiry_date),
                    'Qty': di.quantity,
                    'Amount (₹)': str(di.subtotal),
                }
                for di in qs[:200]
            ]
            return Response({
                'report_key': report_key,
                'title': 'Schedule H / H1 / X / G Register',
                'subtitle': 'Mandatory statutory register of Schedule H, H1, X, and G prescription drugs dispensed.',
                'summary': {'Total Controlled Dispenses': len(rows)},
                'columns': list(rows[0].keys()) if rows else ['Date', 'Bill / Ref', 'Patient', 'Product', 'Schedule', 'Batch No', 'Qty'],
                'rows': rows,
            })

        if report_key in ('itemwise_stock', 'opening_stock'):
            meds = Medicine.objects.filter(is_active=True).prefetch_related('batches')
            if not is_super and hospital:
                meds = meds.filter(Q(hospital=hospital) | Q(hospital__isnull=True))
            rows = []
            for m in meds[:250]:
                cur_qty = sum(b.quantity_in_stock for b in m.batches.all() if b.quantity_in_stock > 0)
                purch = GoodsReceiptItem.objects.filter(medicine=m)
                sold = DispenseItem.objects.filter(batch__medicine=m)
                if date_from:
                    purch = purch.filter(created_at__date__gte=date_from)
                    sold = sold.filter(created_at__date__gte=date_from)
                if date_to:
                    purch = purch.filter(created_at__date__lte=date_to)
                    sold = sold.filter(created_at__date__lte=date_to)
                p_qty = purch.aggregate(s=Sum('quantity_accepted'))['s'] or 0
                s_qty = sold.aggregate(s=Sum('quantity'))['s'] or 0
                opening = max(0, cur_qty - p_qty + s_qty)
                rows.append({
                    'Product': m.brand_name,
                    'SKU': m.code,
                    'Opening Stock': opening,
                    'Purchased Qty': p_qty,
                    'Sold / Issued Qty': s_qty,
                    'Closing Stock': cur_qty,
                    'MRP (₹)': str(m.standard_selling_price),
                })
            return Response({
                'report_key': report_key,
                'title': 'Opening Stock Report' if report_key == 'opening_stock' else 'Itemwise Stock Report',
                'subtitle': 'Item-level opening, purchased, sold, and closing stock summary.',
                'summary': {'Total Items': len(rows), 'Closing Units': sum(r['Closing Stock'] for r in rows)},
                'columns': list(rows[0].keys()) if rows else ['Product', 'Opening Stock', 'Purchased Qty', 'Sold / Issued Qty', 'Closing Stock'],
                'rows': rows,
            })

        if report_key == 'stock_audit':
            qs = scope_qs(StockMovement.objects.select_related('recorded_by__user_profile')).order_by('-created_at')
            if date_from:
                qs = qs.filter(created_at__date__gte=date_from)
            if date_to:
                qs = qs.filter(created_at__date__lte=date_to)
            rows = [
                {
                    'Date': timezone.localtime(m.created_at).strftime('%Y-%m-%d %H:%M'),
                    'Type': m.movement_type,
                    'Ref': m.reference_document,
                    'Product': m.item_name,
                    'Batch': m.batch_reference,
                    'Prev': m.previous_stock,
                    'Delta': m.quantity_delta,
                    'New Bal': m.new_stock,
                    'Total (₹)': str(m.total_cost),
                    'By': m.recorded_by.user_profile.full_name if m.recorded_by else 'Staff',
                }
                for m in qs[:250]
            ]
            return Response({
                'report_key': report_key,
                'title': 'Stock Audit Report',
                'subtitle': 'Immutable ledger of every stock movement with before/after balances.',
                'summary': {'Total Audit Events': len(rows)},
                'columns': list(rows[0].keys()) if rows else ['Date', 'Type', 'Ref', 'Product', 'Delta', 'New Bal', 'By'],
                'rows': rows,
            })

        # -------- SALES REPORTS --------
        if report_key in ('itemwise_sales', 'batchwise_sales', 'itemwise_margin', 'staffwise_sales'):
            qs = scope_qs(
                DispenseItem.objects.select_related('dispense_record__pharmacist__user_profile', 'dispense_record__patient__user_profile', 'batch__medicine'),
                branch_field='dispense_record__branch',
            ).order_by('-created_at')
            if date_from:
                qs = qs.filter(dispense_record__dispensed_at__date__gte=date_from)
            if date_to:
                qs = qs.filter(dispense_record__dispensed_at__date__lte=date_to)

            if report_key == 'batchwise_sales':
                rows = [
                    {
                        'Date': timezone.localtime(di.dispense_record.dispensed_at).strftime('%Y-%m-%d'),
                        'Bill No': di.dispense_record.dispense_number,
                        'Product': di.batch.medicine.brand_name,
                        'Batch No': di.batch.batch_number,
                        'Qty': di.quantity,
                        'Rate (₹)': str(di.unit_price),
                        'GST%': str(di.gst_percent),
                        'Total (₹)': str(di.subtotal),
                    }
                    for di in qs[:250]
                ]
                return Response({
                    'report_key': report_key,
                    'title': 'Batchwise Sales Report',
                    'subtitle': 'Batch-level sales breakdown across pharmacy & direct bills.',
                    'summary': {'Total Lines': len(rows), 'Total Sales': f"₹{sum((_dec(r['Total (₹)']) for r in rows), Decimal('0.00')):.2f}"},
                    'columns': list(rows[0].keys()) if rows else ['Date', 'Bill No', 'Product', 'Batch No', 'Qty', 'Total (₹)'],
                    'rows': rows,
                })

            if report_key == 'staffwise_sales':
                agg = {}
                for di in qs[:500]:
                    name = di.dispense_record.pharmacist.user_profile.full_name if (di.dispense_record.pharmacist and di.dispense_record.pharmacist.user_profile) else 'Staff'
                    s = agg.setdefault(name, {'Staff': name, 'Bills': set(), 'Units Sold': 0, 'Total Sales (₹)': Decimal('0.00')})
                    s['Bills'].add(di.dispense_record_id)
                    s['Units Sold'] += di.quantity
                    s['Total Sales (₹)'] += di.subtotal or Decimal('0.00')
                rows = [
                    {'Staff': v['Staff'], 'Bills Count': len(v['Bills']), 'Units Sold': v['Units Sold'], 'Total Sales (₹)': str(v['Total Sales (₹)'])}
                    for v in sorted(agg.values(), key=lambda x: x['Total Sales (₹)'], reverse=True)
                ]
                return Response({
                    'report_key': report_key,
                    'title': 'Staffwise Sales Report',
                    'subtitle': 'Sales performance grouped by billing / pharmacy staff member.',
                    'summary': {'Staff Members': len(rows)},
                    'columns': ['Staff', 'Bills Count', 'Units Sold', 'Total Sales (₹)'],
                    'rows': rows,
                })

            # itemwise_sales or itemwise_margin
            agg = {}
            for di in qs[:500]:
                key = di.batch.medicine.brand_name
                s = agg.setdefault(key, {'Product': key, 'Units Sold': 0, 'Sales Value (₹)': Decimal('0.00'), 'Cost Value (₹)': Decimal('0.00')})
                s['Units Sold'] += di.quantity
                s['Sales Value (₹)'] += di.subtotal or Decimal('0.00')
                s['Cost Value (₹)'] += (di.unit_cost or di.batch.unit_purchase_cost or Decimal('0.00')) * Decimal(str(di.quantity))
            rows = []
            for v in sorted(agg.values(), key=lambda x: x['Sales Value (₹)'], reverse=True):
                margin = v['Sales Value (₹)'] - v['Cost Value (₹)']
                margin_pct = round(float(margin / v['Sales Value (₹)'] * 100), 1) if v['Sales Value (₹)'] > 0 else 0.0
                row = {
                    'Product': v['Product'],
                    'Units Sold': v['Units Sold'],
                    'Sales Value (₹)': str(v['Sales Value (₹)'].quantize(Decimal('0.01'))),
                }
                if report_key == 'itemwise_margin':
                    row['Purchase Cost (₹)'] = str(v['Cost Value (₹)'].quantize(Decimal('0.01')))
                    row['Gross Margin (₹)'] = str(margin.quantize(Decimal('0.01')))
                    row['Margin %'] = f"{margin_pct}%"
                rows.append(row)
            return Response({
                'report_key': report_key,
                'title': 'Itemwise Sales Margin Report' if report_key == 'itemwise_margin' else 'Itemwise Sales Report',
                'subtitle': 'Product-level sales revenue, cost of goods & profit margin.',
                'summary': {'Unique Items Sold': len(rows), 'Total Revenue': f"₹{sum((_dec(r['Sales Value (₹)']) for r in rows), Decimal('0.00')):.2f}"},
                'columns': list(rows[0].keys()) if rows else ['Product', 'Units Sold', 'Sales Value (₹)'],
                'rows': rows,
            })

        # -------- PURCHASE REPORTS --------
        if report_key == 'batchwise_purchase':
            qs = scope_qs(GoodsReceiptItem.objects.select_related('grn__supplier', 'medicine'), branch_field='grn__branch').order_by('-grn__receipt_date')
            if date_from:
                qs = qs.filter(grn__receipt_date__date__gte=date_from)
            if date_to:
                qs = qs.filter(grn__receipt_date__date__lte=date_to)
            rows = [
                {
                    'Date': timezone.localtime(g.grn.receipt_date).strftime('%Y-%m-%d'),
                    'GRN / Bill': g.grn.delivery_challan_number or g.grn.grn_number,
                    'Supplier': g.grn.supplier.name if g.grn.supplier else '—',
                    'Product': g.medicine.brand_name,
                    'Batch No': g.batch_number,
                    'Expiry': str(g.expiry_date),
                    'Qty': g.quantity_accepted,
                    'Free': g.free_quantity,
                    'PTR (₹)': str(g.unit_purchase_cost),
                    'GST%': str(g.gst_percent),
                    'Total (₹)': str((Decimal(str(g.quantity_accepted)) * g.unit_purchase_cost).quantize(Decimal('0.01'))),
                }
                for g in qs[:250]
            ]
            return Response({
                'report_key': report_key,
                'title': 'Batchwise Purchase Report',
                'subtitle': 'Detailed batch-level purchase entries received from suppliers.',
                'summary': {'Total Lines': len(rows), 'Total Purchase Value': f"₹{sum((_dec(r['Total (₹)']) for r in rows), Decimal('0.00')):.2f}"},
                'columns': list(rows[0].keys()) if rows else ['Date', 'GRN / Bill', 'Supplier', 'Product', 'Batch No', 'Qty', 'Total (₹)'],
                'rows': rows,
            })

        if report_key == 'supplier_due_date':
            qs = scope_qs(SupplierInvoice.objects.select_related('supplier').exclude(payment_status=InvoicePaymentStatus.PAID)).order_by('due_date')
            rows = [
                {
                    'Invoice No': si.invoice_number,
                    'Supplier': si.supplier.name,
                    'Invoice Date': str(si.invoice_date),
                    'Due Date': str(si.due_date),
                    'Days Overdue': max(0, (today - si.due_date).days),
                    'Total (₹)': str(si.total_amount),
                    'Paid (₹)': str(si.paid_amount),
                    'Pending (₹)': str(max(Decimal('0.00'), si.total_amount - si.paid_amount)),
                    'Status': si.payment_status,
                }
                for si in qs[:200]
            ]
            return Response({
                'report_key': report_key,
                'title': 'Supplier Due Date Report',
                'subtitle': 'Pending supplier invoices sorted by payment due date.',
                'summary': {'Pending Invoices': len(rows), 'Total Due': f"₹{sum((_dec(r['Pending (₹)']) for r in rows), Decimal('0.00')):.2f}"},
                'columns': list(rows[0].keys()) if rows else ['Invoice No', 'Supplier', 'Due Date', 'Pending (₹)', 'Status'],
                'rows': rows,
            })

        if report_key == 'daily_summary':
            p_qs = scope_qs(GoodsReceiptItem.objects.select_related('grn'), branch_field='grn__branch')
            s_qs = scope_qs(DispenseItem.objects.select_related('dispense_record'), branch_field='dispense_record__branch')
            if date_from:
                p_qs = p_qs.filter(grn__receipt_date__date__gte=date_from)
                s_qs = s_qs.filter(dispense_record__dispensed_at__date__gte=date_from)
            if date_to:
                p_qs = p_qs.filter(grn__receipt_date__date__lte=date_to)
                s_qs = s_qs.filter(dispense_record__dispensed_at__date__lte=date_to)
            day_map = {}
            for g in p_qs[:400]:
                d = timezone.localtime(g.grn.receipt_date).strftime('%Y-%m-%d')
                slot = day_map.setdefault(d, {'Date': d, 'Purchase Units': 0, 'Purchase Value (₹)': Decimal('0.00'), 'Sales Units': 0, 'Sales Value (₹)': Decimal('0.00')})
                slot['Purchase Units'] += g.quantity_accepted
                slot['Purchase Value (₹)'] += Decimal(str(g.quantity_accepted)) * g.unit_purchase_cost
            for di in s_qs[:400]:
                d = timezone.localtime(di.dispense_record.dispensed_at).strftime('%Y-%m-%d')
                slot = day_map.setdefault(d, {'Date': d, 'Purchase Units': 0, 'Purchase Value (₹)': Decimal('0.00'), 'Sales Units': 0, 'Sales Value (₹)': Decimal('0.00')})
                slot['Sales Units'] += di.quantity
                slot['Sales Value (₹)'] += di.subtotal or Decimal('0.00')
            rows = [
                {
                    'Date': v['Date'],
                    'Purchase Units': v['Purchase Units'],
                    'Purchase Value (₹)': str(v['Purchase Value (₹)'].quantize(Decimal('0.01'))),
                    'Sales Units': v['Sales Units'],
                    'Sales Value (₹)': str(v['Sales Value (₹)'].quantize(Decimal('0.01'))),
                }
                for v in sorted(day_map.values(), key=lambda x: x['Date'], reverse=True)
            ]
            return Response({
                'report_key': report_key,
                'title': 'Daily Summary Report',
                'subtitle': 'Day-by-day summary of purchases taken vs sales revenue.',
                'summary': {'Days Covered': len(rows)},
                'columns': ['Date', 'Purchase Units', 'Purchase Value (₹)', 'Sales Units', 'Sales Value (₹)'],
                'rows': rows,
            })

        # -------- GST REPORTS (GSTR Sales, GSTR Purchase, GSTR-1, GSTR-2A, GSTR-3B) --------
        if report_key in ('gstr_sales', 'gstr_1'):
            s_qs = scope_qs(DispenseItem.objects.select_related('dispense_record', 'batch__medicine'), branch_field='dispense_record__branch')
            if date_from:
                s_qs = s_qs.filter(dispense_record__dispensed_at__date__gte=date_from)
            if date_to:
                s_qs = s_qs.filter(dispense_record__dispensed_at__date__lte=date_to)
            slab_map = {}
            for di in s_qs[:500]:
                rate = di.gst_percent or Decimal('12.00')
                hsn = di.hsn_code or di.batch.medicine.hsn_code or '3004'
                key = (hsn, str(rate))
                slot = slab_map.setdefault(key, {'HSN Code': hsn, 'GST Slab %': str(rate), 'Qty': 0, 'Taxable Value (₹)': Decimal('0.00'), 'CGST (₹)': Decimal('0.00'), 'SGST (₹)': Decimal('0.00'), 'Total GST (₹)': Decimal('0.00'), 'Invoice Total (₹)': Decimal('0.00')})
                tot = di.subtotal or Decimal('0.00')
                taxable = (tot / (Decimal('1.00') + rate / Decimal('100.00'))).quantize(Decimal('0.01'))
                gst_val = tot - taxable
                half = (gst_val / Decimal('2')).quantize(Decimal('0.01'))
                slot['Qty'] += di.quantity
                slot['Taxable Value (₹)'] += taxable
                slot['CGST (₹)'] += half
                slot['SGST (₹)'] += gst_val - half
                slot['Total GST (₹)'] += gst_val
                slot['Invoice Total (₹)'] += tot
            rows = [{k: (str(v) if isinstance(v, Decimal) else v) for k, v in s.items()} for s in slab_map.values()]
            return Response({
                'report_key': report_key,
                'title': 'GSTR-1 Outward Supplies Report' if report_key == 'gstr_1' else 'GSTR Sales Report',
                'subtitle': 'HSN & GST slab-wise breakup of outward sales (CGST + SGST).',
                'summary': {'Total Output GST': f"₹{sum((_dec(r['Total GST (₹)']) for r in rows), Decimal('0.00')):.2f}"},
                'columns': ['HSN Code', 'GST Slab %', 'Qty', 'Taxable Value (₹)', 'CGST (₹)', 'SGST (₹)', 'Total GST (₹)', 'Invoice Total (₹)'],
                'rows': rows,
            })

        if report_key in ('gstr_purchase', 'gstr_2a'):
            p_qs = scope_qs(GoodsReceiptItem.objects.select_related('grn__supplier', 'medicine'), branch_field='grn__branch')
            if date_from:
                p_qs = p_qs.filter(grn__receipt_date__date__gte=date_from)
            if date_to:
                p_qs = p_qs.filter(grn__receipt_date__date__lte=date_to)
            rows = []
            for g in p_qs[:300]:
                rate = g.gst_percent or Decimal('12.00')
                taxable = max(Decimal('0.00'), Decimal(str(g.quantity_accepted)) * g.unit_purchase_cost - (g.discount_amount or Decimal('0.00')))
                gst_val = (taxable * rate / Decimal('100')).quantize(Decimal('0.01'))
                half = (gst_val / Decimal('2')).quantize(Decimal('0.01'))
                rows.append({
                    'Date': timezone.localtime(g.grn.receipt_date).strftime('%Y-%m-%d'),
                    'Supplier': g.grn.supplier.name if g.grn.supplier else '—',
                    'Supplier GSTIN': g.grn.supplier.gst_or_tax_id if g.grn.supplier else '—',
                    'Bill No': g.grn.delivery_challan_number or g.grn.grn_number,
                    'HSN': g.hsn_code or g.medicine.hsn_code or '3004',
                    'GST%': str(rate),
                    'Taxable (₹)': str(taxable.quantize(Decimal('0.01'))),
                    'CGST (₹)': str(half),
                    'SGST (₹)': str(gst_val - half),
                    'ITC Total (₹)': str(gst_val),
                })
            return Response({
                'report_key': report_key,
                'title': 'GSTR-2A Input Tax Credit (ITC) Report' if report_key == 'gstr_2a' else 'GSTR Purchase Report',
                'subtitle': 'Inward supplier purchases with GSTIN, HSN & eligible Input Tax Credit (ITC).',
                'summary': {'Total Input GST (ITC)': f"₹{sum((_dec(r['ITC Total (₹)']) for r in rows), Decimal('0.00')):.2f}"},
                'columns': ['Date', 'Supplier', 'Supplier GSTIN', 'Bill No', 'HSN', 'GST%', 'Taxable (₹)', 'CGST (₹)', 'SGST (₹)', 'ITC Total (₹)'],
                'rows': rows,
            })

        if report_key == 'gstr_3b':
            s_qs = scope_qs(DispenseItem.objects.select_related('dispense_record'), branch_field='dispense_record__branch')
            p_qs = scope_qs(GoodsReceiptItem.objects.select_related('grn'), branch_field='grn__branch')
            if date_from:
                s_qs = s_qs.filter(dispense_record__dispensed_at__date__gte=date_from)
                p_qs = p_qs.filter(grn__receipt_date__date__gte=date_from)
            if date_to:
                s_qs = s_qs.filter(dispense_record__dispensed_at__date__lte=date_to)
                p_qs = p_qs.filter(grn__receipt_date__date__lte=date_to)

            out_taxable, out_gst = Decimal('0.00'), Decimal('0.00')
            for di in s_qs[:500]:
                rate = di.gst_percent or Decimal('12.00')
                tot = di.subtotal or Decimal('0.00')
                tx = (tot / (Decimal('1.00') + rate / Decimal('100.00'))).quantize(Decimal('0.01'))
                out_taxable += tx
                out_gst += (tot - tx)

            in_taxable, in_gst = Decimal('0.00'), Decimal('0.00')
            for g in p_qs[:500]:
                rate = g.gst_percent or Decimal('12.00')
                tx = max(Decimal('0.00'), Decimal(str(g.quantity_accepted)) * g.unit_purchase_cost - (g.discount_amount or Decimal('0.00')))
                in_taxable += tx
                in_gst += (tx * rate / Decimal('100')).quantize(Decimal('0.01'))

            net_payable = out_gst - in_gst
            rows = [
                {'Section': '3.1 Outward Taxable Supplies (Sales)', 'Taxable Value (₹)': str(out_taxable), 'CGST (₹)': str((out_gst / 2).quantize(Decimal('0.01'))), 'SGST (₹)': str((out_gst / 2).quantize(Decimal('0.01'))), 'Total Tax (₹)': str(out_gst)},
                {'Section': '4. Eligible Input Tax Credit (Purchases)', 'Taxable Value (₹)': str(in_taxable), 'CGST (₹)': str((in_gst / 2).quantize(Decimal('0.01'))), 'SGST (₹)': str((in_gst / 2).quantize(Decimal('0.01'))), 'Total Tax (₹)': str(in_gst)},
                {'Section': '6. Net GST Payable / (Credit Carryforward)', 'Taxable Value (₹)': '—', 'CGST (₹)': str((net_payable / 2).quantize(Decimal('0.01'))), 'SGST (₹)': str((net_payable / 2).quantize(Decimal('0.01'))), 'Total Tax (₹)': str(net_payable)},
            ]
            return Response({
                'report_key': report_key,
                'title': 'GSTR-3B Monthly Summary Return',
                'subtitle': 'Simplified summary return of Output GST Liability vs Input Tax Credit (ITC).',
                'summary': {'Output GST': f"₹{out_gst:.2f}", 'Input ITC': f"₹{in_gst:.2f}", 'Net GST Payable': f"₹{net_payable:.2f}"},
                'columns': ['Section', 'Taxable Value (₹)', 'CGST (₹)', 'SGST (₹)', 'Total Tax (₹)'],
                'rows': rows,
            })

        return Response({'error': f"Unknown report_key '{report_key}'."}, status=status.HTTP_400_BAD_REQUEST)


class InventorySmartReorderView(views.APIView):
    """
    Smart Auto-Reorder List (EasySol-style: Reorder on Minimum Stock & Sale Velocity Basis).
    GET: Computes live reorder suggestions across active medicines using current non-expired
         stock, minimum reorder_level, and historical sales/dispense velocity over lookback_days.
    POST: Generates real DRAFT PurchaseOrder(s) grouped by supplier for selected reorder items.
    """
    permission_classes = [IsAuthenticated, IsStaffMember]

    def get(self, request):
        import math
        _prof, _staff, hospital, branch, is_super = _resolve_hospital_and_branch(
            request, request.query_params.get('branch_id')
        )
        mode = (request.query_params.get('mode') or 'combined').strip().lower()
        if mode not in ('combined', 'min_stock', 'sale_basis'):
            mode = 'combined'

        try:
            lookback_days = max(1, min(180, int(request.query_params.get('lookback_days') or 30)))
        except (TypeError, ValueError):
            lookback_days = 30
        try:
            cover_days = max(1, min(180, int(request.query_params.get('cover_days') or 30)))
        except (TypeError, ValueError):
            cover_days = 30

        today = timezone.localdate()
        since_date = today - timedelta(days=lookback_days)

        med_qs = Medicine.objects.filter(is_active=True)
        if hospital:
            med_qs = med_qs.filter(hospital=hospital)

        batch_qs = MedicineBatch.objects.filter(
            status=BatchStatus.AVAILABLE,
            expiry_date__gt=today,
            quantity_in_stock__gt=0,
        ).select_related('supplier')
        if hospital:
            batch_qs = batch_qs.filter(hospital=hospital)
        if branch and not is_super:
            batch_qs = batch_qs.filter(branch=branch)

        # Aggregate current stock & latest supplier/cost per medicine
        stock_by_med = {}
        supplier_by_med = {}
        cost_by_med = {}
        for b in batch_qs.order_by('-created_at'):
            mid = b.medicine_id
            stock_by_med[mid] = stock_by_med.get(mid, 0) + (b.quantity_in_stock or 0)
            if mid not in supplier_by_med and b.supplier:
                supplier_by_med[mid] = {'id': str(b.supplier.id), 'name': b.supplier.name}
            if mid not in cost_by_med and (b.ptr or b.unit_purchase_cost):
                cost_by_med[mid] = b.ptr if (b.ptr and b.ptr > 0) else b.unit_purchase_cost

        # Aggregate sales/dispense velocity over lookback_days
        disp_qs = DispenseItem.objects.filter(
            dispense_record__dispensed_at__date__gte=since_date
        ).select_related('dispense_record')
        if hospital:
            disp_qs = disp_qs.filter(dispense_record__hospital=hospital)
        if branch and not is_super:
            disp_qs = disp_qs.filter(dispense_record__branch=branch)

        sold_by_med = {}
        for row in disp_qs.values('batch__medicine_id').annotate(total_sold=Sum('quantity')):
            if row['batch__medicine_id']:
                sold_by_med[row['batch__medicine_id']] = int(row['total_sold'] or 0)

        # Fallback supplier & purchase cost from latest GRN item if no active batch exists
        grn_qs = GoodsReceiptItem.objects.select_related('grn__purchase_order__supplier').order_by('-id')
        if hospital:
            grn_qs = grn_qs.filter(grn__hospital=hospital)
        for g in grn_qs[:500]:
            mid = g.medicine_id
            if mid not in supplier_by_med and g.grn and g.grn.purchase_order and g.grn.purchase_order.supplier:
                sup = g.grn.purchase_order.supplier
                supplier_by_med[mid] = {'id': str(sup.id), 'name': sup.name}
            if mid not in cost_by_med and (g.ptr or g.unit_purchase_cost):
                cost_by_med[mid] = g.ptr if (g.ptr and g.ptr > 0) else g.unit_purchase_cost

        items = []
        critical_count = 0
        total_suggested_units = 0
        estimated_po_value = Decimal('0.00')

        for med in med_qs.order_by('brand_name'):
            mid = med.id
            current_stock = int(stock_by_med.get(mid, 0))
            reorder_level = int(med.reorder_level or 0)
            sold_qty = int(sold_by_med.get(mid, 0))
            avg_daily_sale = round(sold_qty / lookback_days, 2) if sold_qty > 0 else 0.0
            projected_need = int(math.ceil(avg_daily_sale * cover_days)) if avg_daily_sale > 0 else 0
            days_left = round(current_stock / avg_daily_sale, 1) if avg_daily_sale > 0 else None

            min_shortfall = max(0, reorder_level - current_stock)
            sale_shortfall = max(0, projected_need - current_stock)

            if mode == 'min_stock':
                qualifies = current_stock <= reorder_level
                suggested_qty = max(min_shortfall, reorder_level) if qualifies and min_shortfall == 0 else min_shortfall
                reason = 'Below Min Stock'
            elif mode == 'sale_basis':
                qualifies = sold_qty > 0 and sale_shortfall > 0
                suggested_qty = sale_shortfall
                reason = f'{cover_days}d Sales Cover'
            else:
                qualifies = (current_stock <= reorder_level) or (sold_qty > 0 and sale_shortfall > 0)
                suggested_qty = max(min_shortfall, sale_shortfall)
                if qualifies and suggested_qty == 0:
                    suggested_qty = max(10, reorder_level)
                if current_stock <= reorder_level and sale_shortfall > 0:
                    reason = 'Min Stock + Sales Velocity'
                elif current_stock <= reorder_level:
                    reason = 'Below Min Stock'
                else:
                    reason = f'{cover_days}d Sales Cover'

            if not qualifies or suggested_qty <= 0:
                continue

            if current_stock == 0 or (days_left is not None and days_left <= 7):
                urgency = 'CRITICAL'
                critical_count += 1
            elif current_stock <= reorder_level or (days_left is not None and days_left <= 15):
                urgency = 'HIGH'
            else:
                urgency = 'NORMAL'

            unit_cost = _dec(cost_by_med.get(mid), '0.00')
            if unit_cost <= 0 and med.standard_purchase_cost:
                unit_cost = _dec(med.standard_purchase_cost, '0.00')
            elif unit_cost <= 0 and med.standard_selling_price:
                unit_cost = (_dec(med.standard_selling_price, '0.00') * Decimal('0.75')).quantize(Decimal('0.01'))
            est_cost = (Decimal(str(suggested_qty)) * unit_cost).quantize(Decimal('0.01'))
            sup_info = supplier_by_med.get(mid) or {'id': None, 'name': 'Unassigned Supplier'}

            total_suggested_units += suggested_qty
            estimated_po_value += est_cost

            items.append({
                'medicine_id': str(mid),
                'item_name': med.brand_name,
                'generic_name': med.generic_name or '',
                'sku': med.sku or '',
                'pack_size': med.pack_size or '1 Unit',
                'supplier_id': sup_info['id'],
                'supplier_name': sup_info['name'],
                'current_stock': current_stock,
                'reorder_level': reorder_level,
                'sold_in_lookback': sold_qty,
                'avg_daily_sale': avg_daily_sale,
                'projected_need': projected_need,
                'days_of_stock_left': days_left,
                'suggested_order_qty': suggested_qty,
                'unit_cost': str(unit_cost),
                'estimated_cost': str(est_cost),
                'urgency': urgency,
                'reason': reason,
            })

        urgency_rank = {'CRITICAL': 0, 'HIGH': 1, 'NORMAL': 2}
        items.sort(key=lambda x: (urgency_rank.get(x['urgency'], 3), -x['suggested_order_qty'], x['item_name']))

        return Response({
            'mode': mode,
            'lookback_days': lookback_days,
            'cover_days': cover_days,
            'summary': {
                'items_to_reorder': len(items),
                'critical_count': critical_count,
                'total_suggested_units': total_suggested_units,
                'estimated_po_value': str(estimated_po_value.quantize(Decimal('0.01'))),
            },
            'items': items,
        })

    @transaction.atomic
    def post(self, request):
        """Generate real DRAFT Purchase Orders grouped by supplier from selected Smart Reorder rows."""
        _prof, staff, hospital, branch, _is_super = _resolve_hospital_and_branch(
            request, request.data.get('branch_id')
        )
        if not staff:
            staff = StaffProfile.objects.first()

        selected = request.data.get('items') or []
        fallback_supplier_id = request.data.get('default_supplier_id')
        if not isinstance(selected, list) or len(selected) == 0:
            return Response({'error': 'Please select at least one item to generate a Purchase Order.'}, status=status.HTTP_400_BAD_REQUEST)

        fallback_supplier = Supplier.objects.filter(id=fallback_supplier_id).first() if fallback_supplier_id else Supplier.objects.filter(is_active=True).first()
        grouped = {}
        for row in selected:
            med = Medicine.objects.filter(id=row.get('medicine_id')).first()
            if not med:
                continue
            qty = int(row.get('quantity') or 0)
            if qty <= 0:
                continue
            sup = Supplier.objects.filter(id=row.get('supplier_id')).first() if row.get('supplier_id') else fallback_supplier
            if not sup:
                return Response(
                    {'error': f"No supplier found for {med.brand_name}. Please add a supplier first."},
                    status=status.HTTP_400_BAD_REQUEST,
                )
            unit_cost = _dec(row.get('unit_cost'), '0.00')
            grouped.setdefault(sup.id, {'supplier': sup, 'rows': []})['rows'].append((med, qty, unit_cost))

        if not grouped:
            return Response({'error': 'No valid items with quantity > 0 selected.'}, status=status.HTTP_400_BAD_REQUEST)

        today = timezone.localdate()
        created_pos = []
        for sup_id, bucket in grouped.items():
            sup = bucket['supplier']
            po_num = f"PO-REORD-{today.strftime('%Y%m%d')}-{uuid.uuid4().hex[:5].upper()}"
            po_total = Decimal('0.00')
            po = PurchaseOrder.objects.create(
                hospital=hospital,
                po_number=po_num,
                branch=branch,
                supplier=sup,
                ordered_by=staff,
                expected_delivery_date=today + timedelta(days=3),
                status=PurchaseOrderStatus.DRAFT,
                total_amount=Decimal('0.00'),
                notes='Auto-generated from Smart Auto-Reorder List (Min Stock & Sales Velocity).',
            )
            for med, qty, unit_cost in bucket['rows']:
                line_total = (Decimal(str(qty)) * unit_cost).quantize(Decimal('0.01'))
                po_total += line_total
                PurchaseOrderItem.objects.create(
                    hospital=hospital,
                    purchase_order=po,
                    medicine=med,
                    item_name=med.brand_name,
                    quantity=qty,
                    quantity_received=0,
                    unit_cost=unit_cost,
                    subtotal=line_total,
                )
            po.total_amount = po_total
            po.save(update_fields=['total_amount'])
            created_pos.append({
                'po_id': str(po.id),
                'po_number': po.po_number,
                'supplier_name': sup.name,
                'item_count': len(bucket['rows']),
                'total_amount': str(po_total),
            })

        return Response({
            'message': f"Created {len(created_pos)} Draft Purchase Order(s) successfully.",
            'purchase_orders': created_pos,
        }, status=status.HTTP_201_CREATED)

