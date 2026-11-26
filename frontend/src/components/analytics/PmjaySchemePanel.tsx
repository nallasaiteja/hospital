import React, { useEffect, useState } from 'react';
import {
  ShieldCheck,
  Plus,
  RefreshCw,
  CheckCircle2,
  Clock,
  IndianRupee,
  FileCheck,
  AlertCircle,
  Loader2,
  ArrowRight,
} from 'lucide-react';
import { abdmService } from '../../services/abdmService';
import api from '../../services/api';

interface PmjayPackage {
  code: string;
  name: string;
  specialty: string;
  rate: number;
}

interface PmjayClaim {
  id: string;
  patient_id: string;
  patient_name: string;
  patient_mrn: string;
  pmjay_id: string;
  family_id: string;
  eligibility_status: string;
  package_code: string;
  package_name: string;
  specialty: string;
  package_rate: number;
  patient_payable: number;
  preauth_number: string;
  claim_number: string;
  claim_status: string;
  approved_amount: number;
  settled_amount: number;
  clinical_notes: string;
  created_at: string;
}

const NEXT_STAGE: Record<string, { label: string; next: string } | null> = {
  ELIGIBILITY_CHECKED: { label: 'Submit Pre-Auth', next: 'PREAUTH_SUBMITTED' },
  PREAUTH_SUBMITTED: { label: 'Approve Pre-Auth', next: 'PREAUTH_APPROVED' },
  PREAUTH_APPROVED: { label: 'Submit Claim to TMS', next: 'CLAIM_SUBMITTED' },
  TREATMENT_IN_PROGRESS: { label: 'Submit Claim to TMS', next: 'CLAIM_SUBMITTED' },
  CLAIM_SUBMITTED: { label: 'Mark Settled', next: 'SETTLED' },
  SETTLED: null,
  REJECTED: null,
};

export const PmjaySchemePanel: React.FC<{ isReadOnly?: boolean }> = ({ isReadOnly = false }) => {
  const [packages, setPackages] = useState<PmjayPackage[]>([]);
  const [claims, setClaims] = useState<PmjayClaim[]>([]);
  const [summary, setSummary] = useState<any>({});
  const [patients, setPatients] = useState<any[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [showNewForm, setShowNewForm] = useState(false);
  const [saving, setSaving] = useState(false);

  const [form, setForm] = useState({
    patient_id: '',
    pmjay_id: '',
    family_id: '',
    package_code: 'SG001A',
    clinical_notes: '',
  });

  const loadData = async () => {
    setLoading(true);
    setError(null);
    try {
      const [pkgs, claimsRes, patRes] = await Promise.all([
        abdmService.getPmjayPackages(),
        abdmService.getPmjayClaims(),
        api.get('/core/patients/').then((r) => r.data?.results || r.data || []).catch(() => []),
      ]);
      setPackages(Array.isArray(pkgs) ? pkgs : []);
      setClaims(claimsRes?.results || []);
      setSummary(claimsRes?.summary || {});
      setPatients(Array.isArray(patRes) ? patRes : []);
    } catch (err: any) {
      setError(err?.response?.data?.error || 'Unable to load Ayushman Bharat PM-JAY claims.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const handleCreate = async (e: React.FormEvent) => {
    e.preventDefault();
    setSaving(true);
    setError(null);
    setSuccessMsg(null);
    try {
      await abdmService.createPmjayClaim(form);
      setSuccessMsg('PM-JAY Beneficiary verified & cashless Pre-Authorization submitted (Patient Payable: ₹0).');
      setForm({ patient_id: '', pmjay_id: '', family_id: '', package_code: 'SG001A', clinical_notes: '' });
      setShowNewForm(false);
      await loadData();
    } catch (err: any) {
      setError(err?.response?.data?.error || 'Failed to submit PM-JAY Pre-Authorization.');
    } finally {
      setSaving(false);
    }
  };

  const handleAdvanceStatus = async (claim: PmjayClaim, nextStatus: string) => {
    setError(null);
    try {
      await abdmService.updatePmjayClaim(claim.id, { claim_status: nextStatus });
      setSuccessMsg(`PM-JAY Claim ${claim.preauth_number} updated to ${nextStatus.replace(/_/g, ' ')}.`);
      await loadData();
    } catch (err: any) {
      setError(err?.response?.data?.error || 'Failed to update PM-JAY claim status.');
    }
  };

  const selectedPkg = packages.find((p) => p.code === form.package_code);

  return (
    <div className="space-y-6">
      {/* Header Banner */}
      <div className="p-5 rounded-2xl bg-gradient-to-r from-amber-50 via-white to-emerald-50 border border-amber-200 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-amber-100 text-amber-900 text-[10px] font-bold uppercase tracking-wider">
            <ShieldCheck className="w-3.5 h-3.5" /> Ayushman Bharat PM-JAY &bull; ₹5 Lakh Cashless Coverage
          </div>
          <h2 className="text-lg font-extrabold text-slate-900 mt-1.5">
            PM-JAY Beneficiary Eligibility, HBP Packages &amp; Cashless Claims
          </h2>
          <p className="text-xs text-slate-600 mt-0.5">
            Verify Ayushman cards, select official NHA Health Benefit Packages (HBP 2.2), submit pre-auths, and track government settlements.
          </p>
        </div>
        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            onClick={loadData}
            className="px-3 py-2 rounded-xl bg-white border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-700 inline-flex items-center gap-1.5"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Refresh
          </button>
          {!isReadOnly && (
            <button
              type="button"
              onClick={() => setShowNewForm((s) => !s)}
              className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold inline-flex items-center gap-1.5 shadow-sm"
            >
              <Plus className="w-3.5 h-3.5" /> New PM-JAY Pre-Auth
            </button>
          )}
        </div>
      </div>

      {/* KPI Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-xs">
          <div className="text-xs font-semibold text-slate-500">PM-JAY Beneficiaries</div>
          <div className="text-2xl font-extrabold text-slate-900 mt-1">{summary.total_beneficiaries ?? 0}</div>
          <div className="text-[11px] text-emerald-700 font-medium mt-0.5">100% Cashless (₹0 Patient Copay)</div>
        </div>
        <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-xs">
          <div className="text-xs font-semibold text-slate-500">Pre-Auth Approved</div>
          <div className="text-2xl font-extrabold text-cyan-700 mt-1">{summary.preauth_approved_count ?? 0}</div>
          <div className="text-[11px] text-slate-500 mt-0.5">Approved for HBP Treatment</div>
        </div>
        <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-xs">
          <div className="text-xs font-semibold text-slate-500">Total HBP Package Value</div>
          <div className="text-2xl font-extrabold text-slate-900 mt-1">
            ₹{Number(summary.total_package_value || 0).toLocaleString('en-IN')}
          </div>
          <div className="text-[11px] text-slate-500 mt-0.5">Capped at ₹5,00,000 / family / yr</div>
        </div>
        <div className="p-4 rounded-2xl bg-white border border-slate-200 shadow-xs">
          <div className="text-xs font-semibold text-slate-500">Government Settled</div>
          <div className="text-2xl font-extrabold text-emerald-700 mt-1">
            ₹{Number(summary.total_settled_amount || 0).toLocaleString('en-IN')}
          </div>
          <div className="text-[11px] text-slate-500 mt-0.5">{summary.settled_count ?? 0} claims settled</div>
        </div>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" /> <span>{error}</span>
        </div>
      )}
      {successMsg && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" /> <span>{successMsg}</span>
        </div>
      )}

      {/* New PM-JAY Pre-Auth Form */}
      {showNewForm && (
        <form onSubmit={handleCreate} className="p-6 rounded-2xl bg-white border border-emerald-200 shadow-sm space-y-4">
          <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
            <FileCheck className="w-4 h-4 text-emerald-600" /> Verify Ayushman Card &amp; Create Cashless Pre-Authorization
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Select Patient *</label>
              <select
                required
                value={form.patient_id}
                onChange={(e) => setForm({ ...form, patient_id: e.target.value })}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
              >
                <option value="">-- Choose HMS Patient --</option>
                {patients.map((p) => (
                  <option key={p.id} value={p.id}>
                    {p.medical_record_number} — {p.user_profile?.first_name} {p.user_profile?.last_name}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">PM-JAY / Ayushman Card ID *</label>
              <input
                required
                placeholder="e.g. P9M8J7A6Y"
                value={form.pmjay_id}
                onChange={(e) => setForm({ ...form, pmjay_id: e.target.value })}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs uppercase font-mono"
              />
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Ration Card / SECC Family ID</label>
              <input
                placeholder="e.g. FAM-2026-00981"
                value={form.family_id}
                onChange={(e) => setForm({ ...form, family_id: e.target.value })}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
              />
            </div>
            <div className="md:col-span-2">
              <label className="block text-xs font-semibold text-slate-700 mb-1">Official HBP 2.2 Package *</label>
              <select
                required
                value={form.package_code}
                onChange={(e) => setForm({ ...form, package_code: e.target.value })}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs bg-white"
              >
                {packages.map((pkg) => (
                  <option key={pkg.code} value={pkg.code}>
                    [{pkg.code}] {pkg.name} ({pkg.specialty}) — ₹{pkg.rate.toLocaleString('en-IN')}
                  </option>
                ))}
              </select>
            </div>
            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Fixed Government Tariff</label>
              <div className="px-3 py-2 rounded-xl bg-emerald-50 border border-emerald-200 text-xs font-bold text-emerald-800 flex items-center justify-between">
                <span className="inline-flex items-center gap-1">
                  <IndianRupee className="w-3.5 h-3.5" />
                  {selectedPkg ? selectedPkg.rate.toLocaleString('en-IN') : '0'}
                </span>
                <span className="text-[10px] font-semibold">Patient Pays ₹0</span>
              </div>
            </div>
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Clinical Justification / Diagnosis Notes</label>
            <textarea
              rows={2}
              placeholder="Primary diagnosis, planned procedure, and clinical indication for pre-auth..."
              value={form.clinical_notes}
              onChange={(e) => setForm({ ...form, clinical_notes: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-xs"
            />
          </div>
          <div className="flex items-center gap-2">
            <button
              type="submit"
              disabled={saving}
              className="px-5 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-bold inline-flex items-center gap-1.5 disabled:opacity-50"
            >
              {saving ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <CheckCircle2 className="w-3.5 h-3.5" />}
              <span>Submit PM-JAY Pre-Authorization</span>
            </button>
            <button
              type="button"
              onClick={() => setShowNewForm(false)}
              className="px-4 py-2 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50"
            >
              Cancel
            </button>
          </div>
        </form>
      )}

      {/* Claims Table */}
      <div className="bg-white rounded-2xl border border-slate-200 overflow-x-auto shadow-xs">
        {loading ? (
          <div className="p-8 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
            <Loader2 className="w-4 h-4 animate-spin text-emerald-600" /> Loading PM-JAY claims...
          </div>
        ) : (
          <table className="w-full text-xs text-left">
            <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase text-[10px]">
              <tr>
                <th className="p-3">Beneficiary / Patient</th>
                <th className="p-3">PM-JAY ID</th>
                <th className="p-3">HBP Package</th>
                <th className="p-3">Pre-Auth / Claim #</th>
                <th className="p-3 text-right">Package Rate</th>
                <th className="p-3 text-right">Settled</th>
                <th className="p-3">Status</th>
                {!isReadOnly && <th className="p-3 text-right">Next Action</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {claims.map((c) => {
                const action = NEXT_STAGE[c.claim_status];
                return (
                  <tr key={c.id} className="hover:bg-slate-50/60">
                    <td className="p-3">
                      <div className="font-bold text-slate-900">{c.patient_name}</div>
                      <div className="text-[11px] font-mono text-slate-500">{c.patient_mrn}</div>
                    </td>
                    <td className="p-3 font-mono font-semibold text-amber-800">{c.pmjay_id}</td>
                    <td className="p-3">
                      <div className="font-semibold text-slate-900">{c.package_name}</div>
                      <div className="text-[10px] text-slate-500">{c.package_code} &bull; {c.specialty}</div>
                    </td>
                    <td className="p-3 font-mono text-[11px]">
                      <div>{c.preauth_number || '—'}</div>
                      {c.claim_number && <div className="text-emerald-700">{c.claim_number}</div>}
                    </td>
                    <td className="p-3 text-right font-bold text-slate-900">₹{c.package_rate.toLocaleString('en-IN')}</td>
                    <td className="p-3 text-right font-bold text-emerald-700">₹{c.settled_amount.toLocaleString('en-IN')}</td>
                    <td className="p-3">
                      <span
                        className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          c.claim_status === 'SETTLED'
                            ? 'bg-emerald-50 text-emerald-700'
                            : c.claim_status === 'PREAUTH_APPROVED'
                            ? 'bg-cyan-50 text-cyan-800'
                            : 'bg-amber-50 text-amber-800'
                        }`}
                      >
                        <Clock className="w-3 h-3" /> {c.claim_status.replace(/_/g, ' ')}
                      </span>
                    </td>
                    {!isReadOnly && (
                      <td className="p-3 text-right">
                        {action ? (
                          <button
                            type="button"
                            onClick={() => handleAdvanceStatus(c, action.next)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-[11px] font-semibold"
                          >
                            <span>{action.label}</span>
                            <ArrowRight className="w-3 h-3" />
                          </button>
                        ) : (
                          <span className="text-[11px] text-emerald-700 font-semibold">Completed</span>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
              {claims.length === 0 && (
                <tr>
                  <td colSpan={isReadOnly ? 7 : 8} className="p-8 text-center text-slate-500">
                    No PM-JAY cashless claims recorded yet. Click <strong>New PM-JAY Pre-Auth</strong> to verify an Ayushman beneficiary.
                  </td>
                </tr>
              )}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
};
