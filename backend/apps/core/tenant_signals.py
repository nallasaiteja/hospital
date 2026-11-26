from django.db.models.signals import pre_save
from django.dispatch import receiver
from apps.core.tenant_context import get_current_hospital_id

# Ordered parent FK attribute names from which hospital_id can be automatically derived
PARENT_HOSPITAL_ATTRS = (
    'branch',
    'primary_branch',
    'patient',
    'invoice',
    'appointment',
    'admission',
    'emergency_encounter',
    'ward',
    'prescription',
    'dispense',
    'purchase_order',
    'requisition',
    'quotation',
    'grn',
    'supplier_return',
    'stock_transfer',
    'stock_adjustment',
    'pharmacy_return',
    'reconciliation',
    'asset',
    'fixed_asset',
    'doctor',
    'staff',
    'employee',
    'lab_order',
    'radiology_order',
    'claim',
    'journal_entry',
    'financial_account',
    'bank_account',
    'investment',
    'loan',
    'liability',
    'budget',
    'tariff_plan',
    'package',
    'subscription',
    'theatre',
    'ambulance',
    'vacancy',
    'training_program',
)


def _derive_hospital_id(instance):
    for attr in PARENT_HOSPITAL_ATTRS:
        if not hasattr(instance, f'{attr}_id'):
            continue
        parent_id = getattr(instance, f'{attr}_id', None)
        if not parent_id:
            continue
        try:
            parent = getattr(instance, attr, None)
            if parent is None:
                continue
            if getattr(parent, 'hospital_id', None):
                return parent.hospital_id
            if getattr(parent, 'branch_id', None) and getattr(parent, 'branch', None):
                if getattr(parent.branch, 'hospital_id', None):
                    return parent.branch.hospital_id
            if getattr(parent, 'primary_branch_id', None) and getattr(parent, 'primary_branch', None):
                if getattr(parent.primary_branch, 'hospital_id', None):
                    return parent.primary_branch.hospital_id
        except Exception:
            continue
    return get_current_hospital_id()


@receiver(pre_save)
def stamp_tenant_hospital_id(sender, instance, **kwargs):
    """
    Automatically populates `hospital_id` on any tenant-owned model before save
    if not explicitly supplied, deriving from parent FK or active request tenant context.
    """
    if not hasattr(instance, 'hospital_id'):
        return
    if instance.hospital_id:
        return
    # Skip Hospital itself
    if sender._meta.db_table == 'hms_hospitals':
        return
    derived_id = _derive_hospital_id(instance)
    if derived_id:
        instance.hospital_id = derived_id
