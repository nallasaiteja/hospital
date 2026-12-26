from django.urls import path
from apps.core.views import SystemInfoView, BranchListView
from apps.core.patient_views import (
    PatientDashboardStatsView,
    PatientManagementView,
    PatientDetailView,
    PatientFullEMRView,
    PatientMedicalHistoryView,
    PatientConsentView,
    PatientConsentRevokeView,
    PatientDocumentView,
    PatientDuplicatesView,
    PatientMergeView,
)
from apps.core.complaint_views import (
    ComplaintStaffOptionsView,
    PatientComplaintListCreateView,
    PatientComplaintDetailView,
)

from apps.core.nabh_governance_views import (
    ClinicalFormTemplateViewSet,
    HospitalSecurityPolicyView,
    LoginLockoutCheckView,
)

app_name = 'core'

urlpatterns = [
    path('info/', SystemInfoView.as_view(), name='system-info'),
    path('branches/', BranchListView.as_view(), name='branch-list'),

    # Section 5: Patient Management & EMR
    path('patients/dashboard-stats/', PatientDashboardStatsView.as_view(), name='patient-dashboard-stats'),
    path('patients/duplicates/', PatientDuplicatesView.as_view(), name='patient-duplicates'),
    path('patients/merge/', PatientMergeView.as_view(), name='patient-merge'),
    path('patients/', PatientManagementView.as_view(), name='patient-management'),
    path('patients/<uuid:pk>/', PatientDetailView.as_view(), name='patient-detail'),
    path('patients/<uuid:pk>/emr/', PatientFullEMRView.as_view(), name='patient-emr'),
    path('patients/<uuid:pk>/medical-history/', PatientMedicalHistoryView.as_view(), name='patient-medical-history'),
    path('patients/<uuid:pk>/consents/', PatientConsentView.as_view(), name='patient-consents'),
    path('patients/<uuid:pk>/consents/<uuid:consent_id>/revoke/', PatientConsentRevokeView.as_view(), name='patient-consent-revoke'),
    path('patients/<uuid:pk>/documents/', PatientDocumentView.as_view(), name='patient-documents'),

    # Patient Complaints & Upward Hierarchy Escalation
    path('complaints/staff-options/', ComplaintStaffOptionsView.as_view(), name='complaint-staff-options'),
    path('complaints/', PatientComplaintListCreateView.as_view(), name='complaint-list-create'),
    path('complaints/<uuid:pk>/', PatientComplaintDetailView.as_view(), name='complaint-detail'),

    # NABH Core Governance: Clinical Form Templates (AAC.5b) & Security Policies / Lockout (DOM.4a/4b/4c)
    path('clinical-templates/', ClinicalFormTemplateViewSet.as_view({'get': 'list', 'post': 'create'}), name='clinical-template-list'),
    path('clinical-templates/<uuid:pk>/', ClinicalFormTemplateViewSet.as_view({'get': 'retrieve', 'patch': 'partial_update', 'put': 'update', 'delete': 'destroy'}), name='clinical-template-detail'),
    path('security-policy/', HospitalSecurityPolicyView.as_view(), name='hospital-security-policy'),
    path('auth-lockout/', LoginLockoutCheckView.as_view(), name='login-lockout-check'),
]
