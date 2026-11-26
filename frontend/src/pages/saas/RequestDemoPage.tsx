import React, { useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import {
  ArrowLeft,
  CheckCircle2,
  ShieldCheck,
  Building2,
  Calendar,
  Phone,
  Mail,
  User,
  MapPin,
  Loader2,
  AlertCircle,
  Sparkles,
  Clock,
  Layers,
} from 'lucide-react';
import { platformService } from '../../services/platformService';

export const RequestDemoPage: React.FC = () => {
  const [searchParams] = useSearchParams();
  const initialPlan = searchParams.get('plan') || '';

  const [form, setForm] = useState({
    full_name: '',
    work_email: '',
    phone: '',
    hospital_name: '',
    hospital_type: 'MULTI_SPECIALTY',
    bed_capacity: '50-200 Beds',
    city: '',
    preferred_date: '',
    message: initialPlan ? `Interested in the ${initialPlan} plan.` : '',
  });

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submittedRef, setSubmittedRef] = useState<any | null>(null);

  const handleChange = (
    e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement>
  ) => {
    setForm((prev) => ({ ...prev, [e.target.name]: e.target.value }));
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setSubmitting(true);
    try {
      const payload: Record<string, any> = { ...form };
      if (!payload.preferred_date) {
        delete payload.preferred_date;
      }
      const res = await platformService.submitDemoRequest(payload);
      setSubmittedRef(res?.demo_request || { hospital_name: form.hospital_name });
    } catch (err: any) {
      const apiErr = err?.response?.data;
      if (typeof apiErr === 'object' && apiErr !== null) {
        const firstMsg = Object.values(apiErr).flat().join(' ');
        setError(firstMsg || 'Please check your details and try again.');
      } else {
        setError('Unable to submit your demo request right now. Please try again.');
      }
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      {/* Top Bar */}
      <header className="bg-white border-b border-slate-200">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 h-16 flex items-center justify-between">
          <Link to="/" className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-cyan-600 to-blue-700 text-white flex items-center justify-center font-black text-lg shadow-sm">
              M
            </div>
            <div>
              <div className="text-base font-extrabold tracking-tight text-slate-900 leading-none">
                Merugu
              </div>
              <div className="text-[10px] font-semibold uppercase tracking-widest text-cyan-700 mt-0.5">
                Hospital Cloud SaaS
              </div>
            </div>
          </Link>

          <Link
            to="/"
            className="inline-flex items-center gap-1.5 text-xs sm:text-sm font-semibold text-slate-600 hover:text-slate-900 transition"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>Back to Merugu</span>
          </Link>
        </div>
      </header>

      {/* Main Split Section */}
      <main className="flex-1 max-w-7xl w-full mx-auto px-4 sm:px-6 lg:px-8 py-12 lg:py-16">
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-10 items-start">
          {/* Left Column: Value Proposition */}
          <div className="lg:col-span-5 space-y-6">
            <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-cyan-50 border border-cyan-200 text-cyan-800 text-xs font-semibold">
              <Sparkles className="w-3.5 h-3.5 text-cyan-600" />
              <span>Personalized 30-Minute Product Walkthrough</span>
            </div>

            <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight text-slate-900 leading-tight">
              See How <span className="text-cyan-700">Merugu</span> Streamlines Your Entire Hospital
            </h1>

            <p className="text-sm sm:text-base text-slate-600 leading-relaxed">
              Schedule a live walkthrough with our healthcare solutions team. We&apos;ll tailor the demo to your
              hospital&apos;s bed capacity, departments, billing structure, and ABDM compliance goals.
            </p>

            <div className="space-y-4 pt-2">
              {[
                {
                  icon: Layers,
                  title: 'End-to-End Clinical & Financial Demo',
                  desc: 'OPD/IPD EMR, Lab & Radiology, Pharmacy, TPA Billing, OPD Census Analytics, and HR/Payroll.',
                },
                {
                  icon: ShieldCheck,
                  title: 'ABHA, ABDM v3 & Data Isolation',
                  desc: 'See how per-hospital PostgreSQL RLS, 22-role RBAC, and ABDM FHIR R4 exchange work out of the box.',
                },
                {
                  icon: Clock,
                  title: 'Fast Onboarding & Migration Roadmap',
                  desc: 'Get a custom launch timeline, subscription pricing estimate, and staff training plan.',
                },
              ].map((item) => {
                const Icon = item.icon;
                return (
                  <div key={item.title} className="flex items-start gap-3.5">
                    <div className="w-9 h-9 rounded-xl bg-cyan-50 border border-cyan-100 text-cyan-700 flex items-center justify-center shrink-0 mt-0.5">
                      <Icon className="w-4 h-4" />
                    </div>
                    <div>
                      <h3 className="text-sm font-bold text-slate-900">{item.title}</h3>
                      <p className="text-xs text-slate-600 mt-0.5 leading-relaxed">{item.desc}</p>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Right Column: Form Card */}
          <div className="lg:col-span-7">
            <div className="bg-white rounded-2xl border border-slate-200 shadow-xl p-6 sm:p-8">
              {submittedRef ? (
                <div className="text-center py-8 space-y-4">
                  <div className="w-14 h-14 rounded-full bg-emerald-50 border border-emerald-200 text-emerald-600 flex items-center justify-center mx-auto">
                    <CheckCircle2 className="w-7 h-7" />
                  </div>
                  <h2 className="text-2xl font-extrabold text-slate-900">Demo Request Received!</h2>
                  <p className="text-sm text-slate-600 max-w-md mx-auto leading-relaxed">
                    Thank you, <strong>{form.full_name}</strong>. Your request for{' '}
                    <strong>{submittedRef.hospital_name || form.hospital_name}</strong> has been sent directly to the
                    Merugu Super Admin &amp; Solutions team. We will contact you at{' '}
                    <span className="font-mono text-cyan-700">{form.work_email}</span> shortly.
                  </p>
                  {submittedRef.id && (
                    <div className="inline-block px-3 py-1 rounded-lg bg-slate-100 text-slate-600 text-xs font-mono">
                      Reference ID: {String(submittedRef.id).slice(0, 8).toUpperCase()}
                    </div>
                  )}
                  <div className="pt-4 flex flex-wrap justify-center gap-3">
                    <Link
                      to="/"
                      className="px-5 py-2.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-sm font-semibold transition"
                    >
                      Return to Merugu Home
                    </Link>
                  </div>
                </div>
              ) : (
                <>
                  <div className="mb-6">
                    <h2 className="text-xl font-extrabold text-slate-900">Request a Live Demo</h2>
                    <p className="text-xs text-slate-500 mt-1">
                      Fill in your details below — our team typically responds within 2 business hours.
                    </p>
                  </div>

                  {error && (
                    <div className="mb-5 p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-start gap-2">
                      <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
                      <span>{error}</span>
                    </div>
                  )}

                  <form onSubmit={handleSubmit} className="space-y-4">
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">
                          Full Name *
                        </label>
                        <div className="relative">
                          <User className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                          <input
                            type="text"
                            name="full_name"
                            required
                            value={form.full_name}
                            onChange={handleChange}
                            placeholder="Dr. Ramesh Kumar"
                            className="w-full pl-9 pr-3.5 py-2.5 rounded-xl border border-slate-300 text-sm focus:outline-none focus:border-cyan-600 focus:ring-2 focus:ring-cyan-500/15"
                          />
                        </div>
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">
                          Work Email *
                        </label>
                        <div className="relative">
                          <Mail className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                          <input
                            type="email"
                            name="work_email"
                            required
                            value={form.work_email}
                            onChange={handleChange}
                            placeholder="director@yourhospital.com"
                            className="w-full pl-9 pr-3.5 py-2.5 rounded-xl border border-slate-300 text-sm focus:outline-none focus:border-cyan-600 focus:ring-2 focus:ring-cyan-500/15"
                          />
                        </div>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">
                          Phone Number *
                        </label>
                        <div className="relative">
                          <Phone className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                          <input
                            type="tel"
                            name="phone"
                            required
                            value={form.phone}
                            onChange={handleChange}
                            placeholder="+91 98765 43210"
                            className="w-full pl-9 pr-3.5 py-2.5 rounded-xl border border-slate-300 text-sm focus:outline-none focus:border-cyan-600 focus:ring-2 focus:ring-cyan-500/15"
                          />
                        </div>
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">
                          Hospital / Clinic Name *
                        </label>
                        <div className="relative">
                          <Building2 className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                          <input
                            type="text"
                            name="hospital_name"
                            required
                            value={form.hospital_name}
                            onChange={handleChange}
                            placeholder="City Care Multi-Specialty Hospital"
                            className="w-full pl-9 pr-3.5 py-2.5 rounded-xl border border-slate-300 text-sm focus:outline-none focus:border-cyan-600 focus:ring-2 focus:ring-cyan-500/15"
                          />
                        </div>
                      </div>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">
                          Facility Type
                        </label>
                        <select
                          name="hospital_type"
                          value={form.hospital_type}
                          onChange={handleChange}
                          className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-sm bg-white focus:outline-none focus:border-cyan-600"
                        >
                          <option value="MULTI_SPECIALTY">Multi-Specialty Hospital</option>
                          <option value="SUPER_SPECIALTY">Super-Specialty Hospital</option>
                          <option value="CLINIC">Polyclinic / Outpatient Clinic</option>
                          <option value="HOSPITAL_CHAIN">Multi-Branch Hospital Chain</option>
                          <option value="DIAGNOSTIC">Diagnostic &amp; Imaging Center</option>
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">
                          Bed Capacity
                        </label>
                        <select
                          name="bed_capacity"
                          value={form.bed_capacity}
                          onChange={handleChange}
                          className="w-full px-3 py-2.5 rounded-xl border border-slate-300 text-sm bg-white focus:outline-none focus:border-cyan-600"
                        >
                          <option value="OPD / Clinic Only">OPD / Clinic Only</option>
                          <option value="Under 50 Beds">Under 50 Beds</option>
                          <option value="50-200 Beds">50 – 200 Beds</option>
                          <option value="200-500 Beds">200 – 500 Beds</option>
                          <option value="500+ Beds / Chain">500+ Beds / Chain</option>
                        </select>
                      </div>

                      <div>
                        <label className="block text-xs font-semibold text-slate-700 mb-1">
                          City
                        </label>
                        <div className="relative">
                          <MapPin className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                          <input
                            type="text"
                            name="city"
                            value={form.city}
                            onChange={handleChange}
                            placeholder="Hyderabad"
                            className="w-full pl-9 pr-3 py-2.5 rounded-xl border border-slate-300 text-sm focus:outline-none focus:border-cyan-600"
                          />
                        </div>
                      </div>
                    </div>

                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                        Preferred Demo Date (Optional)
                      </label>
                      <div className="relative">
                        <Calendar className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                        <input
                          type="date"
                          name="preferred_date"
                          value={form.preferred_date}
                          onChange={handleChange}
                          className="w-full pl-9 pr-3.5 py-2.5 rounded-xl border border-slate-300 text-sm focus:outline-none focus:border-cyan-600"
                        />
                      </div>
                    </div>

                    <div>
                      <label className="block text-xs font-semibold text-slate-700 mb-1">
                        Key Requirements / Modules of Interest (Optional)
                      </label>
                      <textarea
                        name="message"
                        rows={3}
                        value={form.message}
                        onChange={handleChange}
                        placeholder="Tell us about your branches, ABDM integration needs, billing, or lab/pharmacy workflows..."
                        className="w-full px-3.5 py-2.5 rounded-xl border border-slate-300 text-sm focus:outline-none focus:border-cyan-600 focus:ring-2 focus:ring-cyan-500/15"
                      />
                    </div>

                    <button
                      type="submit"
                      disabled={submitting}
                      className="w-full py-3.5 px-5 rounded-xl bg-gradient-to-r from-cyan-600 to-blue-600 hover:from-cyan-700 hover:to-blue-700 disabled:opacity-60 text-white font-bold text-sm shadow-lg shadow-cyan-600/20 transition flex items-center justify-center gap-2"
                    >
                      {submitting ? (
                        <>
                          <Loader2 className="w-4 h-4 animate-spin" />
                          <span>Submitting Demo Request...</span>
                        </>
                      ) : (
                        <span>Schedule My Merugu Demo</span>
                      )}
                    </button>
                  </form>
                </>
              )}
            </div>
          </div>
        </div>
      </main>
    </div>
  );
};
