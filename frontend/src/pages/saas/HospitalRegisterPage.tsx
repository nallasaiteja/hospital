import React, { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { Building2, CheckCircle2, ShieldCheck, ArrowLeft, Layers } from 'lucide-react';
import { platformService } from '../../services/platformService';

const AVAILABLE_MODULES = [
  'OPD', 'IPD', 'EMERGENCY', 'PHARMACY', 'LAB', 'RADIOLOGY',
  'BILLING', 'INSURANCE', 'INVENTORY', 'HR_PAYROLL', 'OT_ICU', 'REPORTS',
];

export const HospitalRegisterPage: React.FC = () => {
  const [plans, setPlans] = useState<any[]>([]);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitted, setSubmitted] = useState<any | null>(null);

  const [form, setForm] = useState({
    hospital_name: '',
    registration_number: '',
    hospital_type: 'MULTI_SPECIALTY',
    contact_person: '',
    email: '',
    phone: '',
    address: '',
    city: '',
    state: '',
    number_of_beds: 50,
    number_of_branches: 1,
    requested_plan: '',
    required_modules: ['OPD', 'PATIENTS', 'BILLING', 'REPORTS'] as string[],
  });

  useEffect(() => {
    platformService.getPublicPlans().then(setPlans).catch(() => {});
  }, []);

  const toggleModule = (mod: string) => {
    setForm((prev) => ({
      ...prev,
      required_modules: prev.required_modules.includes(mod)
        ? prev.required_modules.filter((m) => m !== mod)
        : [...prev.required_modules, mod],
    }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setSubmitting(true);
    setError(null);
    try {
      const payload = {
        ...form,
        requested_plan: form.requested_plan || null,
      };
      const res = await platformService.registerHospital(payload);
      setSubmitted(res);
    } catch (err: any) {
      setError(err.response?.data?.error || err.userMessage || 'Unable to submit registration.');
    } finally {
      setSubmitting(false);
    }
  };

  if (submitted) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
        <div className="max-w-lg w-full bg-white rounded-2xl border border-slate-200 shadow-sm p-8 text-center space-y-4">
          <div className="w-14 h-14 rounded-2xl bg-emerald-50 text-emerald-600 border border-emerald-200 flex items-center justify-center mx-auto">
            <CheckCircle2 className="w-8 h-8" />
          </div>
          <h1 className="text-2xl font-bold text-slate-900">Registration Submitted</h1>
          <p className="text-sm text-slate-600">{submitted.message}</p>
          <div className="bg-slate-50 rounded-xl p-4 text-left text-xs space-y-1 border border-slate-200">
            <p><strong>Hospital:</strong> {submitted.registration?.hospital_name}</p>
            <p><strong>Registration #:</strong> {submitted.registration?.registration_number}</p>
            <p><strong>Admin Email:</strong> {submitted.registration?.email}</p>
            <p><strong>Status:</strong> <span className="text-amber-700 font-bold">PENDING PLATFORM REVIEW</span></p>
          </div>
          <div className="pt-2 flex justify-center gap-3">
            <Link to="/" className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50">
              Back to Home
            </Link>
            <Link to="/staff/login" className="px-4 py-2 rounded-xl bg-cyan-600 text-white text-xs font-semibold hover:bg-cyan-700">
              Go to Login
            </Link>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 py-10 px-4">
      <div className="max-w-3xl mx-auto space-y-6">
        <div className="flex items-center justify-between">
          <Link to="/" className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-cyan-700">
            <ArrowLeft className="w-4 h-4" /> Back to Portal
          </Link>
          <span className="inline-flex items-center gap-1.5 px-3 py-1 rounded-full bg-cyan-50 text-cyan-800 border border-cyan-200 text-xs font-semibold">
            <ShieldCheck className="w-3.5 h-3.5" /> Multi-Tenant SaaS Onboarding
          </span>
        </div>

        <div className="bg-white rounded-2xl border border-slate-200 shadow-sm p-6 sm:p-8 space-y-6">
          <div className="border-b border-slate-200 pb-4">
            <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2.5">
              <Building2 className="w-6 h-6 text-cyan-600" />
              Register Your Hospital / Clinic
            </h1>
            <p className="text-xs sm:text-sm text-slate-500 mt-1">
              Apply for an isolated, enterprise-ready HMS tenant workspace with dedicated branches, roles, and clinical modules.
            </p>
          </div>

          {error && (
            <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-medium">
              {error}
            </div>
          )}

          <form onSubmit={handleSubmit} className="space-y-5">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Hospital / Organization Name *</label>
                <input required value={form.hospital_name} onChange={(e) => setForm({ ...form, hospital_name: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm focus:border-cyan-600 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Clinical Registration Number *</label>
                <input required value={form.registration_number} onChange={(e) => setForm({ ...form, registration_number: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm focus:border-cyan-600 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Hospital Type *</label>
                <select value={form.hospital_type} onChange={(e) => setForm({ ...form, hospital_type: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm bg-white focus:border-cyan-600 outline-none">
                  <option value="MULTI_SPECIALTY">Multi-Specialty Hospital</option>
                  <option value="SUPER_SPECIALTY">Super-Specialty Hospital</option>
                  <option value="CLINIC">Outpatient Clinic / Polyclinic</option>
                  <option value="DIAGNOSTIC_CENTER">Diagnostic & Imaging Center</option>
                  <option value="NURSING_HOME">Nursing Home / Maternity</option>
                  <option value="TEACHING_HOSPITAL">Medical College & Teaching Hospital</option>
                </select>
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Primary Contact Person *</label>
                <input required value={form.contact_person} onChange={(e) => setForm({ ...form, contact_person: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm focus:border-cyan-600 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Official Admin Email *</label>
                <input type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm focus:border-cyan-600 outline-none" />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Phone Number *</label>
                <input required value={form.phone} onChange={(e) => setForm({ ...form, phone: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm focus:border-cyan-600 outline-none" />
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1">Facility Address *</label>
              <textarea required rows={2} value={form.address} onChange={(e) => setForm({ ...form, address: e.target.value })}
                className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm focus:border-cyan-600 outline-none" />
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-4 gap-4">
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">City *</label>
                <input required value={form.city} onChange={(e) => setForm({ ...form, city: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm" />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">State *</label>
                <input required value={form.state} onChange={(e) => setForm({ ...form, state: e.target.value })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm" />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Total Beds</label>
                <input type="number" min={1} value={form.number_of_beds} onChange={(e) => setForm({ ...form, number_of_beds: Number(e.target.value) })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm" />
              </div>
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1">Branches</label>
                <input type="number" min={1} value={form.number_of_branches} onChange={(e) => setForm({ ...form, number_of_branches: Number(e.target.value) })}
                  className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm" />
              </div>
            </div>

            {plans.length > 0 && (
              <div>
                <label className="block text-xs font-semibold text-slate-700 mb-1.5">Preferred Subscription Tier</label>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                  {plans.map((p) => (
                    <button
                      type="button"
                      key={p.id}
                      onClick={() => setForm({ ...form, requested_plan: p.id })}
                      className={`p-3 rounded-xl border text-left transition ${
                        form.requested_plan === p.id ? 'border-cyan-600 bg-cyan-50/70 ring-1 ring-cyan-600' : 'border-slate-200 hover:border-slate-300'
                      }`}
                    >
                      <div className="font-bold text-xs text-slate-900">{p.name}</div>
                      <div className="text-[11px] text-slate-500 mt-0.5">Up to {p.max_branches} branch(es) &bull; {p.max_beds} beds</div>
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5 flex items-center gap-1.5">
                <Layers className="w-3.5 h-3.5 text-cyan-600" /> Required Hospital Modules
              </label>
              <div className="flex flex-wrap gap-2">
                {AVAILABLE_MODULES.map((mod) => {
                  const active = form.required_modules.includes(mod);
                  return (
                    <button
                      type="button"
                      key={mod}
                      onClick={() => toggleModule(mod)}
                      className={`px-3 py-1 rounded-full text-xs font-semibold border transition ${
                        active ? 'bg-cyan-600 text-white border-cyan-600' : 'bg-white text-slate-600 border-slate-300 hover:bg-slate-50'
                      }`}
                    >
                      {mod}
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="pt-2 flex justify-end">
              <button
                type="submit"
                disabled={submitting}
                className="px-6 py-2.5 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-sm font-semibold shadow-sm transition disabled:opacity-50"
              >
                {submitting ? 'Submitting Application...' : 'Submit Hospital Registration'}
              </button>
            </div>
          </form>
        </div>
      </div>
    </div>
  );
};
