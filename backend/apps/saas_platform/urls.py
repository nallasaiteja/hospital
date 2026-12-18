from django.urls import path
from apps.saas_platform.views import (
    PublicSubscriptionPlanListView,
    PublicHospitalDirectoryView,
    PublicHospitalDetailView,
    HospitalRegistrationSubmitView,
    PublicDemoRequestSubmitView,
    SuperAdminDemoRequestListView,
    SuperAdminDemoRequestDetailView,
    PlatformDashboardView,
    PlatformHospitalListView,
    PlatformHospitalDetailView,
    PlatformRegistrationListView,
    PlatformRegistrationReviewView,
    PlatformPlanListCreateView,
    PlatformPlanDetailView,
    PlatformSubscriptionListCreateView,
    PlatformAuditLogListView,
    TenantSettingsView,
    ServedHospitalsMetricsView,
    SuperAdminRegisterHospitalWithAdminView,
)
from apps.saas_platform.license_views import (
    LicenseStatusView,
    LicenseVerifyView,
    RazorpaySubscriptionWebhookView,
)

app_name = 'saas_platform'

urlpatterns = [
    # Public Onboarding, Plan Catalog, Demo Requests & Hospital Directory
    path('public/plans/', PublicSubscriptionPlanListView.as_view(), name='public-plans'),
    path('public/hospitals/', PublicHospitalDirectoryView.as_view(), name='public-hospitals'),
    path('public/hospitals/<str:code>/', PublicHospitalDetailView.as_view(), name='public-hospital-detail'),
    path('register-hospital/', HospitalRegistrationSubmitView.as_view(), name='register-hospital'),
    path('demo-request/', PublicDemoRequestSubmitView.as_view(), name='public-demo-request'),

    # Super Admin / Platform Admin Demo Requests Inbox
    path('demo-requests/', SuperAdminDemoRequestListView.as_view(), name='demo-requests-list'),
    path('demo-requests/<uuid:pk>/', SuperAdminDemoRequestDetailView.as_view(), name='demo-requests-detail'),

    # Platform Super Admin Console
    path('dashboard/', PlatformDashboardView.as_view(), name='platform-dashboard'),
    path('hospitals/', PlatformHospitalListView.as_view(), name='platform-hospitals'),
    path('hospitals/<uuid:pk>/', PlatformHospitalDetailView.as_view(), name='platform-hospital-detail'),
    path('registrations/', PlatformRegistrationListView.as_view(), name='platform-registrations'),
    path('registrations/<uuid:pk>/review/', PlatformRegistrationReviewView.as_view(), name='platform-registration-review'),
    path('plans/', PlatformPlanListCreateView.as_view(), name='platform-plans'),
    path('plans/<uuid:pk>/', PlatformPlanDetailView.as_view(), name='platform-plan-detail'),
    path('subscriptions/', PlatformSubscriptionListCreateView.as_view(), name='platform-subscriptions'),
    path('audit-logs/', PlatformAuditLogListView.as_view(), name='platform-audit-logs'),

    # Super Admin / Platform Admin Served Hospitals Aggregate Metrics & Direct Registration with Linked Admin
    path('served-hospitals-metrics/', ServedHospitalsMetricsView.as_view(), name='served-hospitals-metrics'),
    path('hospitals/register-with-admin/', SuperAdminRegisterHospitalWithAdminView.as_view(), name='register-hospital-with-admin'),

    # Tenant Self-Configuration & Onboarding
    path('tenant/settings/', TenantSettingsView.as_view(), name='tenant-settings'),

    # Central License Management API & Verified Payment Webhooks
    path('license/status/', LicenseStatusView.as_view(), name='license-status'),
    path('license/verify/', LicenseVerifyView.as_view(), name='license-verify'),
    path('webhooks/razorpay-subscription/', RazorpaySubscriptionWebhookView.as_view(), name='razorpay-subscription-webhook'),
]
