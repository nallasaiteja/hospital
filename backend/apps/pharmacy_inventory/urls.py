from django.urls import path, include
from rest_framework.routers import DefaultRouter
from .views import (
    MedicineViewSet, PrescriptionViewSet,
    SupplierViewSet, PurchaseOrderViewSet, ReceiveGoodsView,
    StockMovementViewSet, HospitalAssetViewSet
)
from .pharmacy_views import (
    PharmacyDashboardStatsView, MedicineBatchViewSet,
    PurchaseRequisitionViewSet, GoodsReceiptNoteViewSet,
    SupplierInvoiceViewSet, PrescriptionDispenseView,
    IPDMedicationIssueView, StockTransferViewSet,
    StockAdjustmentViewSet, PharmacyReturnViewSet,
    StockReconciliationViewSet, InventoryValuationView,
    PharmacyFinancialReportsView, BarcodeLookupView,
    LowStockReorderAlertsView
)

from .procurement_views import (
    SupplierManagementViewSet, ProcurementRequisitionViewSet,
    SupplierQuotationViewSet, ComparativeStatementViewSet,
    ProcurementPurchaseOrderViewSet, SupplierReturnViewSet,
    SupplierCreditNoteViewSet, SupplierPaymentScheduleViewSet,
    SupplierOutstandingBalancesView, VendorPerformanceReportView
)

from .nabh_safety_views import (
    CrashCartInventoryViewSet,
    MedicationErrorReportViewSet,
    MedicineSafetyFlagsView,
)
from .inventory_hub_views import (
    InventoryHubSummaryView,
    InventoryQuickPurchaseView,
    InventoryQuickSaleView,
    InventoryQuickReturnWriteOffView,
    WardStockRequestListCreateView,
    WardStockRequestActionView,
)
from .inventory_erp_views import (
    InventoryBatchPurchaseView,
    InventoryBatchSaleView,
    InventoryERPReportView,
    InventorySmartReorderView,
)

app_name = 'pharmacy_inventory'

router = DefaultRouter()
router.register(r'medicines', MedicineViewSet, basename='medicine')
router.register(r'batches', MedicineBatchViewSet, basename='medicine-batch')
router.register(r'prescriptions', PrescriptionViewSet, basename='prescription')
router.register(r'suppliers', SupplierManagementViewSet, basename='supplier')
router.register(r'purchase-orders', ProcurementPurchaseOrderViewSet, basename='purchase-order')
router.register(r'requisitions', ProcurementRequisitionViewSet, basename='requisition')
router.register(r'purchase-requisitions', ProcurementRequisitionViewSet, basename='purchase-requisition')
router.register(r'quotations', SupplierQuotationViewSet, basename='supplier-quotation')
router.register(r'comparative-statements', ComparativeStatementViewSet, basename='comparative-statement')
router.register(r'supplier-returns', SupplierReturnViewSet, basename='supplier-return')
router.register(r'credit-notes', SupplierCreditNoteViewSet, basename='supplier-credit-note')
router.register(r'payment-schedules', SupplierPaymentScheduleViewSet, basename='supplier-payment-schedule')
router.register(r'grns', GoodsReceiptNoteViewSet, basename='goods-receipt-note')
router.register(r'supplier-invoices', SupplierInvoiceViewSet, basename='supplier-invoice')
router.register(r'transfers', StockTransferViewSet, basename='stock-transfer')
router.register(r'adjustments', StockAdjustmentViewSet, basename='stock-adjustment')
router.register(r'returns', PharmacyReturnViewSet, basename='pharmacy-return')
router.register(r'reconciliations', StockReconciliationViewSet, basename='stock-reconciliation')
router.register(r'stock-movements', StockMovementViewSet, basename='stock-movement')
router.register(r'assets', HospitalAssetViewSet, basename='hospital-asset')
router.register(r'crash-carts', CrashCartInventoryViewSet, basename='crash-cart')
router.register(r'medication-errors', MedicationErrorReportViewSet, basename='medication-error')

urlpatterns = [
    path('', include(router.urls)),
    path('dashboard-stats/', PharmacyDashboardStatsView.as_view(), name='pharmacy-dashboard-stats'),
    path('dispense/', PrescriptionDispenseView.as_view(), name='pharmacy-dispense'),
    path('ipd-issue/', IPDMedicationIssueView.as_view(), name='pharmacy-ipd-issue'),
    path('valuation/', InventoryValuationView.as_view(), name='pharmacy-valuation'),
    path('financial-reports/', PharmacyFinancialReportsView.as_view(), name='pharmacy-financial-reports'),
    path('barcode-lookup/', BarcodeLookupView.as_view(), name='pharmacy-barcode-lookup'),
    path('reorder-alerts/', LowStockReorderAlertsView.as_view(), name='pharmacy-reorder-alerts'),
    path('outstanding-balances/', SupplierOutstandingBalancesView.as_view(), name='supplier-outstanding-balances'),
    path('vendor-performance/', VendorPerformanceReportView.as_view(), name='vendor-performance-reports'),
    path('purchase-orders/<uuid:pk>/receive/', ReceiveGoodsView.as_view(), name='purchase-order-receive'),
    path('medicines/<uuid:pk>/safety-flags/', MedicineSafetyFlagsView.as_view(), name='medicine-safety-flags'),
    path('inventory-hub/summary/', InventoryHubSummaryView.as_view(), name='inventory-hub-summary'),
    path('inventory-hub/quick-purchase/', InventoryQuickPurchaseView.as_view(), name='inventory-hub-quick-purchase'),
    path('inventory-hub/quick-sale/', InventoryQuickSaleView.as_view(), name='inventory-hub-quick-sale'),
    path('inventory-hub/quick-return-writeoff/', InventoryQuickReturnWriteOffView.as_view(), name='inventory-hub-quick-return-writeoff'),
    path('inventory-hub/ward-requests/', WardStockRequestListCreateView.as_view(), name='inventory-hub-ward-requests'),
    path('inventory-hub/ward-requests/<uuid:pk>/action/', WardStockRequestActionView.as_view(), name='inventory-hub-ward-request-action'),
    path('inventory-hub/batch-purchase/', InventoryBatchPurchaseView.as_view(), name='inventory-hub-batch-purchase'),
    path('inventory-hub/batch-sale/', InventoryBatchSaleView.as_view(), name='inventory-hub-batch-sale'),
    path('inventory-hub/reports/<str:report_key>/', InventoryERPReportView.as_view(), name='inventory-hub-erp-report'),
    path('inventory-hub/smart-reorder/', InventorySmartReorderView.as_view(), name='inventory-hub-smart-reorder'),
]

