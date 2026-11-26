import api from './api';

export const abdmService = {
  getDashboard: () => api.get('/abdm/dashboard/').then((r) => r.data),
  getConfig: () => api.get('/abdm/config/').then((r) => r.data),
  updateConfig: (payload: Record<string, any>) => api.patch('/abdm/config/', payload).then((r) => r.data),
  getMappings: (patientId?: string) =>
    api.get('/abdm/mappings/', { params: patientId ? { patient_id: patientId } : undefined }).then((r) => r.data),
  requestRegistrationOtp: (payload: { patient_id: string; encrypted_login_id: string; login_hint?: string; otp_system?: string }) =>
    api.post('/abdm/abha/register-otp/', payload).then((r) => r.data),
  verifyRegistrationOtp: (payload: { patient_id: string; txn_id: string; encrypted_otp: string }) =>
    api.post('/abdm/abha/verify-otp/', payload).then((r) => r.data),
  linkPatientAbha: (payload: { patient_id: string; abha_number?: string; abha_address?: string; patient_authorized: boolean; verification_method?: string }) =>
    api.post('/abdm/abha/link/', payload).then((r) => r.data),
  scanAbhaQr: (qr_payload: string) =>
    api.post('/abdm/abha/scan-qr/', { qr_payload }).then((r) => r.data),
  generateFhirBundle: (patientId: string, recordType: string, sourceId?: string) =>
    api.get('/abdm/fhir/bundle/', {
      params: { patient_id: patientId, record_type: recordType, ...(sourceId ? { source_id: sourceId } : {}) },
    }).then((r) => r.data),
  getConsents: (patientId?: string) =>
    api.get('/abdm/consents/', { params: patientId ? { patient_id: patientId } : undefined }).then((r) => r.data),
  createConsent: (payload: Record<string, any>) => api.post('/abdm/consents/', payload).then((r) => r.data),
  actOnConsent: (consentId: string, action: 'GRANT' | 'DENY' | 'REVOKE') =>
    api.post(`/abdm/consents/${consentId}/action/`, { action }).then((r) => r.data),
  getExchanges: () => api.get('/abdm/exchanges/').then((r) => r.data),
  initiateExchange: (payload: { consent_id: string; record_type: string; request_type?: string }) =>
    api.post('/abdm/exchanges/', payload).then((r) => r.data),
  getAuditLogs: () => api.get('/abdm/audit-logs/').then((r) => r.data),

  // PM-JAY (Ayushman Bharat ₹5 Lakh Cashless Scheme)
  getPmjayPackages: () => api.get('/abdm/pmjay/packages/').then((r) => r.data),
  getPmjayClaims: (status?: string) =>
    api.get('/abdm/pmjay/claims/', { params: status && status !== 'ALL' ? { status } : undefined }).then((r) => r.data),
  createPmjayClaim: (payload: Record<string, any>) =>
    api.post('/abdm/pmjay/claims/', payload).then((r) => r.data),
  updatePmjayClaim: (id: string, payload: Record<string, any>) =>
    api.patch(`/abdm/pmjay/claims/${id}/`, payload).then((r) => r.data),

  // DHIS2 Public Health Aggregate Reporting
  getDhis2Aggregate: (params?: { from_date?: string; to_date?: string }) =>
    api.get('/abdm/dhis2/aggregate/', { params }).then((r) => r.data),
  recordDhis2Submission: (payload: Record<string, any>) =>
    api.post('/abdm/dhis2/submissions/', payload).then((r) => r.data),
};
