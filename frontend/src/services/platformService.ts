import api from './api';

export const platformService = {
  getPublicPlans: () => api.get('/platform/public/plans/').then((r) => r.data),
  getPublicHospitals: (q?: string) =>
    api.get('/platform/public/hospitals/', { params: q ? { q } : undefined }).then((r) => r.data),
  getPublicHospitalByCode: (code: string) =>
    api.get(`/platform/public/hospitals/${encodeURIComponent(code)}/`).then((r) => r.data),
  registerHospital: (payload: Record<string, any>) =>
    api.post('/platform/register-hospital/', payload).then((r) => r.data),
  submitDemoRequest: (payload: Record<string, any>) =>
    api.post('/platform/demo-request/', payload).then((r) => r.data),
  getDemoRequests: (status?: string) =>
    api.get('/platform/demo-requests/', { params: status && status !== 'ALL' ? { status } : undefined }).then((r) => r.data),
  updateDemoRequest: (id: string, payload: { status?: string; admin_notes?: string }) =>
    api.patch(`/platform/demo-requests/${id}/`, payload).then((r) => r.data),

  // Platform Super Admin APIs
  getDashboard: () => api.get('/platform/dashboard/').then((r) => r.data),
  getHospitals: (status?: string) =>
    api.get('/platform/hospitals/', { params: status ? { status } : undefined }).then((r) => r.data),
  updateHospital: (id: string, payload: Record<string, any>) =>
    api.patch(`/platform/hospitals/${id}/`, payload).then((r) => r.data),
  getRegistrations: (status?: string) =>
    api.get('/platform/registrations/', { params: status ? { status } : undefined }).then((r) => r.data),
  reviewRegistration: (id: string, payload: { decision: 'APPROVE' | 'REJECT'; review_notes?: string; plan_id?: string }) =>
    api.post(`/platform/registrations/${id}/review/`, payload).then((r) => r.data),
  getPlans: () => api.get('/platform/plans/').then((r) => r.data),
  createPlan: (payload: Record<string, any>) => api.post('/platform/plans/', payload).then((r) => r.data),
  updatePlan: (id: string, payload: Record<string, any>) =>
    api.patch(`/platform/plans/${id}/`, payload).then((r) => r.data),
  getSubscriptions: (hospitalId?: string) =>
    api.get('/platform/subscriptions/', { params: hospitalId ? { hospital_id: hospitalId } : undefined }).then((r) => r.data),
  assignSubscription: (payload: Record<string, any>) =>
    api.post('/platform/subscriptions/', payload).then((r) => r.data),
  getAuditLogs: () => api.get('/platform/audit-logs/').then((r) => r.data),

  // Tenant Admin Settings & Onboarding
  getTenantSettings: () => api.get('/platform/tenant/settings/').then((r) => r.data),
  updateTenantSettings: (payload: Record<string, any>) =>
    api.patch('/platform/tenant/settings/', payload).then((r) => r.data),
};
