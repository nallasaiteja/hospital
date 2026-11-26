import React, { useEffect, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import {
  Building2,
  MapPin,
  Phone,
  Mail,
  Globe,
  ArrowLeft,
  ArrowRight,
  Stethoscope,
  UserPlus,
  LogIn,
  ShieldCheck,
  Copy,
  Check,
  Loader2,
  AlertCircle,
  HeartPulse,
} from 'lucide-react';
import { platformService } from '../../services/platformService';

interface HospitalBranch {
  id: string;
  name: string;
  code: string;
  city: string;
  state: string;
  address: string;
  phone: string;
  email: string;
  is_headquarters: boolean;
}

interface HospitalDept {
  id: string;
  name: string;
  code: string;
  branch_id: string | null;
}

interface PublicHospitalDetail {
  id: string;
  name: string;
  code: string;
  hospital_type: string;
  city: string;
  state: string;
  country: string;
  address: string;
  logo_url?: string;
  website?: string;
  contact_phone?: string;
  contact_email?: string;
  currency: string;
  timezone: string;
  branches: HospitalBranch[];
  departments: HospitalDept[];
}

export const HospitalPortalPage: React.FC = () => {
  const { hospitalCode } = useParams<{ hospitalCode: string }>();
  const [hospital, setHospital] = useState<PublicHospitalDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    if (!hospitalCode) {
      setError('No hospital code provided.');
      setLoading(false);
      return;
    }

    setLoading(true);
    setError(null);
    platformService
      .getPublicHospitalByCode(hospitalCode)
      .then((data) => {
        setHospital(data);
        if (data?.id) {
          localStorage.setItem('hms_selected_public_hospital_code', data.code);
          localStorage.setItem('hms_selected_public_hospital_name', data.name);
        }
      })
      .catch((err) => {
        setHospital(null);
        setError(
          err?.response?.data?.error ||
            `We could not find an active hospital matching code "${hospitalCode}".`
        );
      })
      .finally(() => setLoading(false));
  }, [hospitalCode]);

  const handleCopyLink = () => {
    const url = window.location.href;
    navigator.clipboard?.writeText(url).then(() => {
      setCopied(true);
      setTimeout(() => setCopied(false), 2000);
    });
  };

  if (loading) {
    return (
      <div className="min-h-screen bg-slate-50 flex flex-col items-center justify-center gap-3 text-slate-600">
        <Loader2 className="w-8 h-8 animate-spin text-cyan-600" />
        <p className="text-sm font-medium">Loading hospital portal...</p>
      </div>
    );
  }

  if (error || !hospital) {
    return (
      <div className="min-h-screen bg-slate-50 flex flex-col items-center justify-center px-4">
        <div className="max-w-md w-full p-8 rounded-2xl bg-white border border-slate-200 shadow-lg text-center">
          <div className="w-12 h-12 rounded-full bg-rose-50 border border-rose-200 text-rose-600 flex items-center justify-center mx-auto mb-4">
            <AlertCircle className="w-6 h-6" />
          </div>
          <h1 className="text-xl font-bold text-slate-900">Hospital Portal Not Found</h1>
          <p className="text-sm text-slate-600 mt-2">{error}</p>
          <div className="mt-6 flex flex-col sm:flex-row gap-2.5 justify-center">
            <Link
              to="/"
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-sm font-semibold transition"
            >
              <ArrowLeft className="w-4 h-4" />
              <span>Browse Merugu Hospitals</span>
            </Link>
            <Link
              to="/register-hospital"
              className="inline-flex items-center justify-center gap-1.5 px-4 py-2.5 rounded-xl border border-slate-300 text-slate-700 hover:bg-slate-50 text-sm font-semibold transition"
            >
              <span>Register a Hospital</span>
            </Link>
          </div>
        </div>
      </div>
    );
  }

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      {/* Top Hospital Branded Header */}
      <header className="sticky top-0 z-40 bg-white/95 backdrop-blur border-b border-slate-200">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-4">
          <div className="flex items-center gap-3 min-w-0">
            {hospital.logo_url ? (
              <img
                src={hospital.logo_url}
                alt={hospital.name}
                className="w-9 h-9 rounded-xl object-cover border border-slate-200 shrink-0"
              />
            ) : (
              <div className="w-9 h-9 rounded-xl bg-cyan-600 text-white flex items-center justify-center font-bold text-base shrink-0">
                {hospital.name.charAt(0).toUpperCase()}
              </div>
            )}
            <div className="truncate">
              <div className="text-sm sm:text-base font-extrabold text-slate-900 truncate leading-tight">
                {hospital.name}
              </div>
              <div className="text-[10px] font-semibold text-slate-500 uppercase tracking-wider">
                {hospital.hospital_type?.replace(/_/g, ' ') || 'Healthcare Facility'} &bull; {hospital.code}
              </div>
            </div>
          </div>

          <div className="flex items-center gap-2 shrink-0">
            <button
              type="button"
              onClick={handleCopyLink}
              className="hidden sm:inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-slate-200 bg-slate-50 hover:bg-slate-100 text-xs font-medium text-slate-700 transition"
              title="Copy shareable hospital portal link"
            >
              {copied ? <Check className="w-3.5 h-3.5 text-emerald-600" /> : <Copy className="w-3.5 h-3.5" />}
              <span>{copied ? 'Link Copied' : 'Share Portal'}</span>
            </button>
            <Link
              to="/"
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold text-cyan-700 hover:bg-cyan-50 border border-cyan-200 transition"
            >
              <ArrowLeft className="w-3.5 h-3.5" />
              <span>Merugu Directory</span>
            </Link>
          </div>
        </div>
      </header>

      {/* Hospital Hero & Quick Portals */}
      <section className="bg-gradient-to-br from-slate-900 via-cyan-950 to-slate-900 text-white py-14">
        <div className="max-w-6xl mx-auto px-4 sm:px-6">
          <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-8">
            <div className="max-w-2xl">
              <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-cyan-500/15 border border-cyan-400/30 text-cyan-200 text-xs font-semibold mb-4">
                <ShieldCheck className="w-3.5 h-3.5" />
                <span>Verified Hospital Portal on Merugu Health Cloud</span>
              </div>
              <h1 className="text-3xl sm:text-4xl font-extrabold tracking-tight leading-tight">
                {hospital.name}
              </h1>
              <div className="mt-4 flex flex-wrap items-center gap-x-5 gap-y-2 text-xs sm:text-sm text-slate-300">
                {(hospital.city || hospital.state) && (
                  <span className="inline-flex items-center gap-1.5">
                    <MapPin className="w-4 h-4 text-cyan-400" />
                    {[hospital.address, hospital.city, hospital.state, hospital.country].filter(Boolean).join(', ')}
                  </span>
                )}
                {hospital.contact_phone && (
                  <span className="inline-flex items-center gap-1.5">
                    <Phone className="w-4 h-4 text-cyan-400" />
                    {hospital.contact_phone}
                  </span>
                )}
                {hospital.contact_email && (
                  <span className="inline-flex items-center gap-1.5">
                    <Mail className="w-4 h-4 text-cyan-400" />
                    {hospital.contact_email}
                  </span>
                )}
                {hospital.website && (
                  <a
                    href={hospital.website}
                    target="_blank"
                    rel="noreferrer"
                    className="inline-flex items-center gap-1.5 text-cyan-300 hover:underline"
                  >
                    <Globe className="w-4 h-4" />
                    Website
                  </a>
                )}
              </div>
            </div>

            {/* Direct Portal Entry Cards */}
            <div className="grid grid-cols-1 sm:grid-cols-3 lg:grid-cols-1 gap-3 w-full lg:w-80 shrink-0">
              <Link
                to={`/patient/login?hospital=${encodeURIComponent(hospital.code)}`}
                className="flex items-center justify-between p-4 rounded-xl bg-cyan-500 hover:bg-cyan-400 text-slate-950 font-bold text-sm shadow-lg transition"
              >
                <span className="inline-flex items-center gap-2.5">
                  <HeartPulse className="w-5 h-5" />
                  <span>Patient Login</span>
                </span>
                <ArrowRight className="w-4 h-4" />
              </Link>
              <Link
                to={`/patient/register?hospital=${encodeURIComponent(hospital.code)}`}
                className="flex items-center justify-between p-4 rounded-xl bg-white/10 hover:bg-white/15 border border-white/20 text-white font-semibold text-sm transition"
              >
                <span className="inline-flex items-center gap-2.5">
                  <UserPlus className="w-5 h-5 text-cyan-300" />
                  <span>New Patient Registration</span>
                </span>
                <ArrowRight className="w-4 h-4" />
              </Link>
              <Link
                to={`/staff/login?hospital=${encodeURIComponent(hospital.code)}`}
                className="flex items-center justify-between p-4 rounded-xl bg-slate-800/90 hover:bg-slate-800 border border-slate-700 text-slate-100 font-semibold text-sm transition"
              >
                <span className="inline-flex items-center gap-2.5">
                  <LogIn className="w-5 h-5 text-cyan-400" />
                  <span>Hospital Staff Login</span>
                </span>
                <ArrowRight className="w-4 h-4" />
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Branches & Departments */}
      <main className="max-w-6xl w-full mx-auto px-4 sm:px-6 py-12 space-y-12 flex-1">
        {/* Branches */}
        <section>
          <div className="flex items-center gap-2 mb-5">
            <Building2 className="w-5 h-5 text-cyan-700" />
            <h2 className="text-xl font-extrabold text-slate-900">
              Hospital Branches ({hospital.branches.length})
            </h2>
          </div>

          {hospital.branches.length === 0 ? (
            <p className="text-sm text-slate-500">Branch directory will appear once branches are configured.</p>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-5">
              {hospital.branches.map((b) => (
                <div
                  key={b.id}
                  className="p-5 rounded-2xl bg-white border border-slate-200 shadow-sm flex flex-col justify-between"
                >
                  <div>
                    <div className="flex items-start justify-between gap-2">
                      <h3 className="text-base font-bold text-slate-900">{b.name}</h3>
                      {b.is_headquarters && (
                        <span className="px-2 py-0.5 rounded-full bg-cyan-50 border border-cyan-200 text-cyan-800 text-[10px] font-bold shrink-0">
                          Main HQ
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] font-mono text-slate-500 mt-0.5">Branch Code: {b.code}</div>

                    <div className="mt-3 space-y-1.5 text-xs text-slate-600">
                      {(b.address || b.city || b.state) && (
                        <div className="flex items-start gap-1.5">
                          <MapPin className="w-3.5 h-3.5 text-slate-400 shrink-0 mt-0.5" />
                          <span>{[b.address, b.city, b.state].filter(Boolean).join(', ')}</span>
                        </div>
                      )}
                      {b.phone && (
                        <div className="flex items-center gap-1.5">
                          <Phone className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                          <span>{b.phone}</span>
                        </div>
                      )}
                      {b.email && (
                        <div className="flex items-center gap-1.5">
                          <Mail className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                          <span>{b.email}</span>
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        {/* Clinical Departments */}
        <section>
          <div className="flex items-center gap-2 mb-5">
            <Stethoscope className="w-5 h-5 text-cyan-700" />
            <h2 className="text-xl font-extrabold text-slate-900">
              Clinical Departments ({hospital.departments.length})
            </h2>
          </div>

          {hospital.departments.length === 0 ? (
            <p className="text-sm text-slate-500">Clinical departments are being configured for this hospital.</p>
          ) : (
            <div className="flex flex-wrap gap-2.5">
              {hospital.departments.map((d) => (
                <div
                  key={d.id}
                  className="px-4 py-2 rounded-xl bg-white border border-slate-200 text-xs font-semibold text-slate-800 shadow-sm"
                >
                  {d.name}
                </div>
              ))}
            </div>
          )}
        </section>
      </main>

      {/* Footer */}
      <footer className="bg-white border-t border-slate-200 py-6">
        <div className="max-w-6xl mx-auto px-4 sm:px-6 flex flex-col sm:flex-row items-center justify-between gap-3 text-xs text-slate-500">
          <div>
            &copy; {new Date().getFullYear()} <strong className="text-slate-800">{hospital.name}</strong>
          </div>
          <Link to="/" className="inline-flex items-center gap-1.5 text-slate-600 hover:text-cyan-700 font-medium">
            <span>Powered by</span>
            <span className="px-2 py-0.5 rounded bg-slate-900 text-white font-bold text-[11px]">Merugu</span>
          </Link>
        </div>
      </footer>
    </div>
  );
};
