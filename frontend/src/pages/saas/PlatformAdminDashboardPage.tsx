import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import {
  Building2, Users, Stethoscope, Activity, ShieldCheck, CheckCircle2,
  XCircle, PauseCircle, PlayCircle, CreditCard, RefreshCw, LogOut, FileText,
} from 'lucide-react';
import { platformService } from '../../services/platformService';
import { useAuth } from '../../context/AuthContext';
import { DemoRequestsInboxPage } from './DemoRequestsInboxPage';

export const PlatformAdminDashboardPage: React.FC = () => {
  const { logout, userProfile } = useAuth();
  const navigate = useNavigate();
  const [tab, setTab] = useState<'overview' | 'hospitals' | 'registrations' | 'demo_requests' | 'plans' | 'audit'>('overview');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [dashboard, setDashboard] = useState<any>(null);
  const [hospitals, setHospitals] = useState<any[]>([]);
  const [registrations, setRegistrations] = useState<any[]>([]);
  const [demoRequests, setDemoRequests] = useState<any[]>([]);
  const [plans, setPlans] = useState<any[]>([]);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);

  const loadAll = async () => {
    setLoading(true);
    setError(null);
    try {
      const [d, h, r, dr, p, a] = await Promise.all([
        platformService.getDashboard(),
        platformService.getHospitals(),
        platformService.getRegistrations(),
        platformService.getDemoRequests().catch(() => []),
        platformService.getPlans(),
        platformService.getAuditLogs(),
      ]);
      setDashboard(d);
      setHospitals(h);
      setRegistrations(r);
      setDemoRequests(Array.isArray(dr) ? dr : []);
      setPlans(p);
      setAuditLogs(a);
    } catch (err: any) {
      setError(err.response?.data?.error || err.userMessage || 'Unable to load Platform Super Admin console.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAll();
  }, []);

  const handleToggleStatus = async (hosp: any) => {
    const nextStatus = hosp.status === 'ACTIVE' ? 'SUSPENDED' : 'ACTIVE';
    await platformService.updateHospital(hosp.id, { status: nextStatus });
    await loadAll();
  };

  const handleReviewRegistration = async (regId: string, decision: 'APPROVE' | 'REJECT') => {
    await platformService.reviewRegistration(regId, { decision });
    await loadAll();
  };

  const kpis = dashboard?.kpis || {};

  return (
    <div className="min-h-screen bg-slate-50">
      <header className="bg-slate-900 text-white px-6 py-4 flex items-center justify-between">
        <div className="flex items-center gap-3">
          <div className="w-9 h-9 rounded-xl bg-cyan-500/20 border border-cyan-400/40 flex items-center justify-center">
            <ShieldCheck className="w-5 h-5 text-cyan-300" />
          </div>
          <div>
            <h1 className="text-base font-bold tracking-tight">Merugu SaaS Platform Control Plane</h1>
            <p className="text-[11px] text-slate-300">Platform Super Administrator &bull; {userProfile?.email}</p>
          </div>
        </div>
        <div className="flex items-center gap-2.5">
          <button onClick={loadAll} className="px-3 py-1.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-xs font-semibold flex items-center gap-1.5">
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
          <button onClick={async () => { await logout(); navigate('/staff/login'); }}
            className="px-3 py-1.5 rounded-xl bg-rose-600/90 hover:bg-rose-600 text-xs font-semibold flex items-center gap-1.5">
            <LogOut className="w-3.5 h-3.5" /> Sign Out
          </button>
        </div>
      </header>

      <main className="max-w-7xl mx-auto p-6 space-y-6">
        <div className="flex flex-wrap gap-2 border-b border-slate-200 pb-3">
          {[
            { id: 'overview', label: 'Platform Overview' },
            { id: 'hospitals', label: `Hospital Tenants (${hospitals.length})` },
            { id: 'demo_requests', label: `Demo Requests (${demoRequests.filter((d) => d.status === 'NEW').length} New)` },
            { id: 'registrations', label: `Registrations (${registrations.filter((r) => r.status === 'PENDING').length} Pending)` },
            { id: 'plans', label: `Subscription Plans (${plans.length})` },
            { id: 'audit', label: 'Platform Audit Logs' },
          ].map((t) => (
            <button
              key={t.id}
              onClick={() => setTab(t.id as any)}
              className={`px-4 py-2 rounded-xl text-xs font-bold transition ${
                tab === t.id ? 'bg-cyan-600 text-white shadow-xs' : 'bg-white text-slate-600 border border-slate-200 hover:bg-slate-100'
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>

        {error && <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-semibold">{error}</div>}
        {loading && <div className="text-xs text-slate-500">Loading platform metrics...</div>}

        {!loading && tab === 'overview' && (
          <div className="space-y-6">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
              {[
                { label: 'Total Hospitals', val: kpis.total_hospitals ?? 0, sub: `${kpis.active_hospitals ?? 0} Active • ${kpis.suspended_hospitals ?? 0} Suspended`, icon: Building2 },
                { label: 'Monthly Recurring Revenue', val: `₹${(kpis.monthly_recurring_revenue ?? 0).toLocaleString('en-IN')}`, sub: `${kpis.active_subscriptions ?? 0} Active • ${kpis.expiring_subscriptions_30d ?? 0} renewing in 30d`, icon: CreditCard },
                { label: 'Expired & Payment Failures', val: `${kpis.expired_subscriptions ?? 0} / ${kpis.payment_failures ?? 0}`, sub: 'Expired/Past-Due Subs • Failed Payments', icon: XCircle },
                { label: 'Leads & Registrations', val: `${kpis.new_demo_requests ?? 0} / ${kpis.pending_registrations ?? 0}`, sub: 'New Demo Requests • Pending Approvals', icon: FileText },
              ].map((c, idx) => {
                const Icon = c.icon;
                return (
                  <div key={idx} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs">
                    <div className="flex items-center justify-between text-slate-500 mb-2">
                      <span className="text-xs font-bold">{c.label}</span>
                      <Icon className="w-4 h-4 text-cyan-600" />
                    </div>
                    <div className="text-2xl font-extrabold text-slate-900">{c.val}</div>
                    <div className="text-[11px] text-slate-500 mt-1">{c.sub}</div>
                  </div>
                );
              })}
            </div>

            {/* Subscription Plan Distribution */}
            {Array.isArray(dashboard?.plan_distribution) && dashboard.plan_distribution.length > 0 && (
              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-3">
                <div className="flex items-center justify-between">
                  <h3 className="text-sm font-bold text-slate-900">HMIS Subscription Plan Distribution</h3>
                  <span className="text-[11px] text-slate-500">Total Users: {kpis.total_users ?? 0} ({kpis.total_doctors ?? 0} Doctors • {kpis.total_patients ?? 0} Patients)</span>
                </div>
                <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
                  {dashboard.plan_distribution.map((p: any) => (
                    <div key={p.plan_code} className="p-3.5 rounded-xl bg-slate-50 border border-slate-200">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-slate-900">{p.plan_name}</span>
                        <span className="text-[10px] font-mono text-cyan-700 font-semibold">{p.plan_code}</span>
                      </div>
                      <div className="text-lg font-extrabold text-slate-900 mt-1">
                        {p.hospitals_count} <span className="text-xs font-medium text-slate-500">hospitals</span>
                      </div>
                      <div className="text-[11px] text-slate-500 mt-0.5">
                        {p.price_amount > 0 ? `₹${Number(p.price_amount).toLocaleString('en-IN')}/mo` : 'Custom Pricing'} &bull; {p.active_subscriptions} active subs
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-center gap-3">
                <Activity className="w-5 h-5 text-emerald-600" />
                <div>
                  <h3 className="text-sm font-bold text-slate-900">Platform Health & Clinical Data Isolation</h3>
                  <p className="text-xs text-slate-500">
                    Database: <strong>{dashboard?.system_health?.database}</strong> &bull; API: <strong>{dashboard?.system_health?.api_status}</strong> &bull; Clinical patient EMR access is strictly disabled for Platform Admin roles.
                  </p>
                </div>
              </div>
              <Stethoscope className="w-5 h-5 text-slate-300" />
            </div>
          </div>
        )}

        {!loading && tab === 'hospitals' && (
          <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto shadow-xs">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase text-[10px]">
                <tr>
                  <th className="p-3">Hospital</th>
                  <th className="p-3">Code</th>
                  <th className="p-3">City / State</th>
                  <th className="p-3">Plan</th>
                  <th className="p-3">Branches / Members</th>
                  <th className="p-3">Status</th>
                  <th className="p-3 text-right">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {hospitals.map((h) => (
                  <tr key={h.id} className="hover:bg-slate-50">
                    <td className="p-3 font-bold text-slate-900">{h.name}</td>
                    <td className="p-3 font-mono text-slate-600">{h.code}</td>
                    <td className="p-3 text-slate-600">{h.city}, {h.state}</td>
                    <td className="p-3">{h.subscription_plan_name || 'Unassigned'}</td>
                    <td className="p-3">{h.branch_count} / {h.member_count}</td>
                    <td className="p-3">
                      <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                        h.status === 'ACTIVE' ? 'bg-emerald-50 text-emerald-700' : 'bg-rose-50 text-rose-700'
                      }`}>{h.status}</span>
                    </td>
                    <td className="p-3 text-right">
                      <button
                        onClick={() => handleToggleStatus(h)}
                        className="px-2.5 py-1 rounded-lg border border-slate-300 text-[11px] font-semibold hover:bg-slate-100 inline-flex items-center gap-1"
                      >
                        {h.status === 'ACTIVE' ? <><PauseCircle className="w-3.5 h-3.5 text-rose-600" /> Suspend</> : <><PlayCircle className="w-3.5 h-3.5 text-emerald-600" /> Activate</>}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {!loading && tab === 'registrations' && (
          <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto shadow-xs">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase text-[10px]">
                <tr>
                  <th className="p-3">Hospital Name</th>
                  <th className="p-3">Reg #</th>
                  <th className="p-3">Contact</th>
                  <th className="p-3">Location</th>
                  <th className="p-3">Status</th>
                  <th className="p-3 text-right">Review</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {registrations.map((r) => (
                  <tr key={r.id}>
                    <td className="p-3 font-bold text-slate-900">{r.hospital_name}</td>
                    <td className="p-3 font-mono">{r.registration_number}</td>
                    <td className="p-3">{r.contact_person}<br /><span className="text-slate-500">{r.email}</span></td>
                    <td className="p-3">{r.city}, {r.state}</td>
                    <td className="p-3 font-bold">{r.status}</td>
                    <td className="p-3 text-right space-x-2">
                      {r.status === 'PENDING' && (
                        <>
                          <button onClick={() => handleReviewRegistration(r.id, 'APPROVE')}
                            className="px-2.5 py-1 rounded-lg bg-emerald-600 text-white text-[11px] font-semibold inline-flex items-center gap-1">
                            <CheckCircle2 className="w-3.5 h-3.5" /> Approve
                          </button>
                          <button onClick={() => handleReviewRegistration(r.id, 'REJECT')}
                            className="px-2.5 py-1 rounded-lg bg-rose-600 text-white text-[11px] font-semibold inline-flex items-center gap-1">
                            <XCircle className="w-3.5 h-3.5" /> Reject
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
                {registrations.length === 0 && (
                  <tr><td colSpan={6} className="p-6 text-center text-slate-500">No registration applications found.</td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}

        {!loading && tab === 'demo_requests' && <DemoRequestsInboxPage />}

        {!loading && tab === 'plans' && (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {plans.map((p) => (
              <div key={p.id} className="bg-white rounded-2xl border border-slate-200 p-5 shadow-xs space-y-2">
                <div className="flex items-center justify-between">
                  <span className="text-xs font-bold text-cyan-800">{p.code}</span>
                  <span className="text-[10px] px-2 py-0.5 rounded-full bg-slate-100 text-slate-600">{p.billing_cycle}</span>
                </div>
                <h3 className="text-base font-bold text-slate-900">{p.name}</h3>
                <div className="text-xl font-extrabold text-slate-900">₹{Number(p.price_amount || 0).toLocaleString('en-IN')}</div>
                <p className="text-xs text-slate-500">{p.description}</p>
                <div className="pt-2 border-t border-slate-100 text-[11px] text-slate-600 space-y-0.5">
                  <div>Branches: <strong>{p.max_branches}</strong> &bull; Beds: <strong>{p.max_beds}</strong></div>
                  <div>Users: <strong>{p.max_users}</strong> &bull; Storage: <strong>{p.storage_limit_gb} GB</strong></div>
                </div>
              </div>
            ))}
          </div>
        )}

        {!loading && tab === 'audit' && (
          <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto shadow-xs">
            <table className="w-full text-xs text-left">
              <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase text-[10px]">
                <tr>
                  <th className="p-3">Timestamp</th>
                  <th className="p-3">Actor</th>
                  <th className="p-3">Action</th>
                  <th className="p-3">Target Hospital</th>
                  <th className="p-3">Entity</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {auditLogs.map((log) => (
                  <tr key={log.id}>
                    <td className="p-3 text-slate-500">{new Date(log.created_at).toLocaleString()}</td>
                    <td className="p-3 font-medium">{log.actor_email}</td>
                    <td className="p-3 font-bold text-cyan-800">{log.action}</td>
                    <td className="p-3">{log.target_hospital_name || 'Platform'}</td>
                    <td className="p-3 font-mono text-[11px]">{log.entity_type}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </main>
    </div>
  );
};
