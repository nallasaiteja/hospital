from django.urls import path
from apps.abdm.views import (
    ABDMConfigView,
    ABDMDashboardView,
    PatientABHAMappingListView,
    ABHARegistrationOTPView,
    ABHAVerifyOTPView,
    ABHALinkPatientView,
    ABHAQRScanView,
    FHIRBundleGeneratorView,
    ABDMConsentListCreateView,
    ABDMConsentActionView,
    ABDMHealthRecordExchangeView,
    ABDMHIUConsentNotifyCallbackView,
    ABDMHIPHealthInfoRequestCallbackView,
    ABDMAuditLogListView,
)
from apps.abdm.pmjay_dhis_views import (
    PMJAYPackageCatalogView,
    PMJAYClaimListCreateView,
    PMJAYClaimDetailView,
    DHIS2AggregateReportView,
    DHIS2SubmissionCreateView,
)

app_name = 'abdm'

urlpatterns = [
    path('config/', ABDMConfigView.as_view(), name='abdm-config'),
    path('dashboard/', ABDMDashboardView.as_view(), name='abdm-dashboard'),
    path('mappings/', PatientABHAMappingListView.as_view(), name='abdm-mappings'),
    path('abha/register-otp/', ABHARegistrationOTPView.as_view(), name='abha-register-otp'),
    path('abha/verify-otp/', ABHAVerifyOTPView.as_view(), name='abha-verify-otp'),
    path('abha/link/', ABHALinkPatientView.as_view(), name='abha-link'),
    path('abha/scan-qr/', ABHAQRScanView.as_view(), name='abha-scan-qr'),
    path('fhir/bundle/', FHIRBundleGeneratorView.as_view(), name='abdm-fhir-bundle'),
    path('consents/', ABDMConsentListCreateView.as_view(), name='abdm-consents'),
    path('consents/<uuid:pk>/action/', ABDMConsentActionView.as_view(), name='abdm-consent-action'),
    path('exchanges/', ABDMHealthRecordExchangeView.as_view(), name='abdm-exchanges'),
    path('audit-logs/', ABDMAuditLogListView.as_view(), name='abdm-audit-logs'),

    # Official ABDM v3 Bridge Callbacks
    path('callbacks/v3/hiu/consent/request/notify', ABDMHIUConsentNotifyCallbackView.as_view(), name='abdm-cb-hiu-notify'),
    path('callbacks/v3/hip/health-information/request', ABDMHIPHealthInfoRequestCallbackView.as_view(), name='abdm-cb-hip-hi-request'),

    # Ayushman Bharat PM-JAY (₹5 Lakh Cashless Scheme)
    path('pmjay/packages/', PMJAYPackageCatalogView.as_view(), name='pmjay-packages'),
    path('pmjay/claims/', PMJAYClaimListCreateView.as_view(), name='pmjay-claims'),
    path('pmjay/claims/<uuid:pk>/', PMJAYClaimDetailView.as_view(), name='pmjay-claim-detail'),

    # DHIS2 Public Health Aggregate Reporting
    path('dhis2/aggregate/', DHIS2AggregateReportView.as_view(), name='dhis2-aggregate'),
    path('dhis2/submissions/', DHIS2SubmissionCreateView.as_view(), name='dhis2-submissions'),
]
