import React, { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import {
  ShieldCheck,
  ArrowRight,
  Stethoscope,
  FlaskConical,
  Pill,
  ReceiptIndianRupee,
  BarChart3,
  Users,
  Globe2,
  CheckCircle2,
  Sparkles,
  HeartPulse,
  Layers,
  Loader2,
  Calendar,
  Building2,
  Workflow,
  ChevronDown,
  Lock,
} from 'lucide-react';
import { platformService } from '../../services/platformService';

interface PublicPlan {
  id: string;
  code: string;
  tier: string;
  name: string;
  description?: string;
  price_amount: string;
  max_branches: number;
  max_users: number;
  max_beds: number;
}

const MODULES = [
  {
    icon: Stethoscope,
    title: 'OPD, IPD & Clinical EMR',
    desc: 'Complete doctor & nurse workspaces, token queues, vitals, progress notes, OT/ICU, and discharge summaries.',
  },
  {
    icon: ShieldCheck,
    title: 'ABHA & ABDM FHIR R4',
    desc: 'Official ABDM v3 readiness: ABHA registration, verification, QR scan, HIE-CM consents, and FHIR health records.',
  },
  {
    icon: FlaskConical,
    title: 'Laboratory & Radiology',
    desc: 'End-to-end sample tracking, diagnostic reporting, critical alerts, and imaging order workflows.',
  },
  {
    icon: Pill,
    title: 'Pharmacy & Inventory',
    desc: 'Batch & expiry tracking, e-prescription dispensing, vendor purchase orders, GRNs, and stock audits.',
  },
  {
    icon: ReceiptIndianRupee,
    title: 'Billing, TPA & Finance',
    desc: 'Cashless insurance claims, cashier shifts, general ledger, P&L statements, and multi-level approvals.',
  },
  {
    icon: BarChart3,
    title: 'OPD Census & Analytics',
    desc: 'Audited clinical volumes, doctor-wise consultation revenue, completion rates, and branch KPIs.',
  },
  {
    icon: Users,
    title: 'HR, Payroll & 22-Role RBAC',
    desc: 'Granular role permissions, duty rosters, leave & payroll management, and multi-hospital visiting staff.',
  },
  {
    icon: HeartPulse,
    title: 'Branded Patient Portal',
    desc: 'Every hospital gets its own branded portal for patient appointments, prescriptions, lab reports, and bills.',
  },
];

const ONBOARDING_STEPS = [
  {
    step: '01',
    icon: Calendar,
    title: 'Request a Personalized Demo',
    desc: 'Share your hospital size, branches, and workflows. Our solutions team walks you through Merugu live.',
  },
  {
    step: '02',
    icon: Workflow,
    title: 'Dedicated Tenant & ABDM Setup',
    desc: 'We provision your isolated hospital workspace, branches, departments, tariffs, and ABDM credentials.',
  },
  {
    step: '03',
    icon: Building2,
    title: 'Go Live Across All Staff & Patients',
    desc: 'Your doctors, nurses, billing, lab, and pharmacy teams launch with role-based access in days.',
  },
];

export const MeruguLandingPage: React.FC = () => {
  const [plans, setPlans] = useState<PublicPlan[]>([]);
  const [loadingPlans, setLoadingPlans] = useState(true);
  const [signInOpen, setSignInOpen] = useState(false);
  const signInMenuRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (signInMenuRef.current && !signInMenuRef.current.contains(e.target as Node)) {
        setSignInOpen(false);
      }
    };
    document.addEventListener('mousedown', handleClickOutside);
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, []);

  useEffect(() => {
    platformService
      .getPublicPlans()
      .then((data) => setPlans(Array.isArray(data) ? data : []))
      .catch(() => setPlans([]))
      .finally(() => setLoadingPlans(false));
  }, []);

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 flex flex-col">
      {/* Sticky Enterprise SaaS Navigation */}
      <header className="sticky top-0 z-40 bg-white/95 backdrop-blur-md border-b border-slate-200/90">
        <div className="max-w-7xl mx-auto px-3.5 sm:px-6 lg:px-8 h-15 sm:h-16 flex items-center justify-between gap-2 sm:gap-4">
          <Link to="/" className="flex items-center gap-2 sm:gap-2.5 shrink-0 min-w-0">
            <div className="w-8 h-8 sm:w-9 sm:h-9 rounded-xl bg-gradient-to-br from-cyan-600 to-blue-700 !text-white flex items-center justify-center font-black text-base sm:text-lg shadow-sm shrink-0">
              M
            </div>
            <div className="min-w-0">
              <div className="text-[15px] sm:text-base font-extrabold tracking-tight text-slate-900 leading-none truncate">
                Merugu
              </div>
              <div className="hidden sm:block text-[10px] font-semibold uppercase tracking-widest text-cyan-700 mt-0.5">
                Hospital Cloud SaaS
              </div>
            </div>
          </Link>

          <nav className="hidden md:flex items-center gap-7 text-sm font-medium text-slate-600">
            <a href="#modules" className="hover:text-cyan-700 transition">
              Platform Modules
            </a>
            <a href="#how-it-works" className="hover:text-cyan-700 transition">
              How It Works
            </a>
            <a href="#pricing" className="hover:text-cyan-700 transition">
              Pricing
            </a>
            <a href="#security" className="hover:text-cyan-700 transition">
              Security &amp; ABDM
            </a>
          </nav>

          <div className="flex items-center gap-2 sm:gap-3 shrink-0">
            <div className="relative" ref={signInMenuRef}>
              <button
                type="button"
                onClick={() => setSignInOpen((o) => !o)}
                className="inline-flex items-center gap-1 text-xs sm:text-sm font-semibold text-slate-700 hover:text-slate-900 px-3 sm:px-3.5 py-2 rounded-xl hover:bg-slate-100 border border-slate-200 transition whitespace-nowrap"
              >
                <span>Sign In</span>
                <ChevronDown className={`w-3.5 h-3.5 shrink-0 transition-transform ${signInOpen ? 'rotate-180' : ''}`} />
              </button>

              {signInOpen && (
                <div className="absolute right-0 mt-2 w-[min(17rem,calc(100vw-1.5rem))] rounded-2xl bg-white border border-slate-200 shadow-xl p-1.5 z-50">
                  <Link
                    to="/staff/login"
                    onClick={() => setSignInOpen(false)}
                    className="flex items-start gap-3 p-2.5 rounded-xl hover:bg-slate-50 transition"
                  >
                    <div className="w-8 h-8 rounded-lg bg-cyan-50 border border-cyan-100 text-cyan-700 flex items-center justify-center shrink-0 mt-0.5">
                      <Lock className="w-4 h-4" />
                    </div>
                    <div>
                      <div className="text-xs font-bold text-slate-900">Hospital Staff Portal</div>
                      <div className="text-[11px] text-slate-500 leading-snug">
                        Doctors, Nurses, Admins &amp; Operations
                      </div>
                    </div>
                  </Link>
                  <Link
                    to="/patient/login"
                    onClick={() => setSignInOpen(false)}
                    className="flex items-start gap-3 p-2.5 rounded-xl hover:bg-slate-50 transition"
                  >
                    <div className="w-8 h-8 rounded-lg bg-emerald-50 border border-emerald-100 text-emerald-700 flex items-center justify-center shrink-0 mt-0.5">
                      <HeartPulse className="w-4 h-4" />
                    </div>
                    <div>
                      <div className="text-xs font-bold text-slate-900">Patient Portal</div>
                      <div className="text-[11px] text-slate-500 leading-snug">
                        Appointments, Prescriptions &amp; Reports
                      </div>
                    </div>
                  </Link>
                </div>
              )}
            </div>
            <Link
              to="/request-demo"
              className="inline-flex items-center gap-1.5 px-3 sm:px-4 py-2 rounded-xl text-xs sm:text-sm font-bold !text-white bg-gradient-to-r from-cyan-600 to-blue-600 hover:from-cyan-700 hover:to-blue-700 shadow-sm transition whitespace-nowrap"
            >
              <span className="sm:hidden">Demo</span>
              <span className="hidden sm:inline">Request a Demo</span>
              <ArrowRight className="w-3.5 h-3.5 sm:w-4 sm:h-4 shrink-0" />
            </Link>
          </div>
        </div>
      </header>

      {/* Centered Enterprise SaaS Hero */}
      <section className="relative overflow-hidden bg-gradient-to-b from-slate-900 via-slate-900 to-cyan-950 text-white">
        <div className="absolute inset-0 opacity-20 pointer-events-none bg-[radial-gradient(circle_at_top_right,_#22d3ee,_transparent_45%),radial-gradient(circle_at_bottom_left,_#3b82f6,_transparent_45%)]" />
        <div className="max-w-7xl mx-auto px-5 sm:px-6 lg:px-8 py-14 sm:py-24 relative z-10">
          <div className="max-w-3xl mx-auto text-center">
            <div className="inline-flex items-center justify-center gap-1.5 px-3.5 py-1.5 rounded-full bg-cyan-50 border border-cyan-200 text-cyan-800 text-[11px] sm:text-xs font-semibold mb-6">
              <Sparkles className="w-3.5 h-3.5 shrink-0 text-cyan-600" />
              <span>Multi-Tenant HMS &bull; ABDM v3 Ready</span>
            </div>

            <h1 className="text-[28px] leading-[1.22] sm:text-5xl lg:text-6xl font-extrabold tracking-tight">
              One Cloud Platform to Run Every{' '}
              <span className="text-transparent bg-clip-text bg-gradient-to-r from-cyan-600 to-blue-600">
                Hospital &amp; Clinic
              </span>
              <span className="hidden sm:inline text-transparent bg-clip-text bg-gradient-to-r from-cyan-600 to-blue-600">
                {' '}&amp; Healthcare Network
              </span>
            </h1>

            <p className="mt-5 sm:mt-6 text-[15px] sm:text-lg text-slate-600 leading-7 sm:leading-relaxed max-w-2xl mx-auto">
              <strong className="text-slate-900">Merugu</strong> unifies EMR, OPD/IPD, billing, pharmacy, lab, and ABHA/ABDM
              <span className="hidden sm:inline"> digital health exchange inside a secure, multi-branch cloud platform built for modern healthcare organizations</span>
              <span className="sm:hidden"> in one secure multi-branch hospital cloud</span>.
            </p>

            <div className="mt-8 sm:mt-10 flex flex-col sm:flex-row items-stretch sm:items-center justify-center gap-3.5 sm:gap-4 max-w-xs sm:max-w-none mx-auto">
              <Link
                to="/request-demo"
                className="inline-flex items-center justify-center gap-2 px-6 sm:px-7 py-3.5 rounded-2xl sm:rounded-xl bg-gradient-to-r from-cyan-600 to-blue-600 hover:from-cyan-700 hover:to-blue-700 !text-white font-bold text-sm sm:text-base shadow-lg shadow-cyan-600/20 transition"
              >
                <Calendar className="w-4 h-4 shrink-0" />
                <span>Request a Demo</span>
                <ArrowRight className="w-4 h-4 shrink-0" />
              </Link>
              <a
                href="#modules"
                className="inline-flex items-center justify-center gap-2 px-6 py-3.5 rounded-2xl sm:rounded-xl bg-white hover:bg-slate-50 border border-slate-200 text-slate-800 font-semibold text-sm sm:text-base shadow-sm transition"
              >
                <span>Explore Modules</span>
              </a>
            </div>

            <div className="mt-12 sm:mt-16 grid grid-cols-2 sm:grid-cols-4 gap-3.5 sm:gap-6 pt-8 border-t border-slate-200/80 text-xs text-center">
              <div className="p-4 sm:p-0 rounded-2xl bg-white sm:bg-transparent border border-slate-200/70 sm:border-0 shadow-xs sm:shadow-none">
                <div className="text-xl sm:text-2xl font-extrabold text-slate-900">27+</div>
                <div className="text-slate-500 mt-1 text-[11px] sm:text-xs">HMS Modules</div>
              </div>
              <div className="p-4 sm:p-0 rounded-2xl bg-white sm:bg-transparent border border-slate-200/70 sm:border-0 shadow-xs sm:shadow-none">
                <div className="text-xl sm:text-2xl font-extrabold text-slate-900">22 Roles</div>
                <div className="text-slate-500 mt-1 text-[11px] sm:text-xs">Granular RBAC</div>
              </div>
              <div className="p-4 sm:p-0 rounded-2xl bg-white sm:bg-transparent border border-slate-200/70 sm:border-0 shadow-xs sm:shadow-none">
                <div className="text-xl sm:text-2xl font-extrabold text-slate-900">RLS</div>
                <div className="text-slate-500 mt-1 text-[11px] sm:text-xs">Tenant Isolated</div>
              </div>
              <div className="p-4 sm:p-0 rounded-2xl bg-white sm:bg-transparent border border-slate-200/70 sm:border-0 shadow-xs sm:shadow-none">
                <div className="text-xl sm:text-2xl font-extrabold text-slate-900">ABDM v3</div>
                <div className="text-slate-500 mt-1 text-[11px] sm:text-xs">ABHA &amp; FHIR R4</div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* National Digital Health & Government Integrations Strip */}
      <section className="py-14 sm:py-16 bg-slate-50 border-b border-slate-200">
        <div className="max-w-7xl mx-auto px-5 sm:px-6 lg:px-8">
          <div className="text-center max-w-2xl mx-auto mb-8 sm:mb-10">
            <span className="text-[11px] sm:text-xs font-bold uppercase tracking-wider text-cyan-700">
              National Healthcare Ecosystem
            </span>
            <h2 className="text-xl sm:text-3xl font-extrabold text-slate-900 mt-2 leading-snug">
              Built-In ABDM, ABHA, PM-JAY &amp; DHIS2
            </h2>
            <p className="sm:hidden text-xs text-slate-500 mt-1.5">Swipe to explore integrations &rarr;</p>
          </div>

          <div className="flex sm:grid sm:grid-cols-2 lg:grid-cols-4 gap-4 sm:gap-5 overflow-x-auto sm:overflow-visible snap-x snap-mandatory no-scrollbar pb-2 -mx-5 px-5 sm:mx-0 sm:px-0">
            {[
              {
                badge: 'ABDM',
                title: 'ABDM',
                subtitle: "India's digital health mission system",
                desc: 'Consent-based FHIR R4 health record exchange (OP, Prescriptions, Lab & Discharge) via HIE-CM.',
                color: 'bg-cyan-50 text-cyan-800 border-cyan-200',
              },
              {
                badge: 'ABHA',
                title: 'ABHA',
                subtitle: 'Create and manage health IDs',
                desc: '14-digit ABHA linking, live camera QR scanning, Scan & Share walk-in intake, and verification.',
                color: 'bg-blue-50 text-blue-800 border-blue-200',
              },
              {
                badge: 'PM-JAY',
                title: 'PMJAY',
                subtitle: 'Affordable health coverage scheme',
                desc: 'Ayushman Bharat ₹5 Lakh cashless workflow with HBP 2.2 package rates, pre-auths, and claim tracking.',
                color: 'bg-emerald-50 text-emerald-800 border-emerald-200',
              },
              {
                badge: 'DHIS2',
                title: 'DHIS',
                subtitle: 'Health data information system',
                desc: 'Zero-PII aggregate public health reporting exported in standard DHIS2 dataValueSets JSON & CSV.',
                color: 'bg-indigo-50 text-indigo-800 border-indigo-200',
              },
            ].map((item) => (
              <div
                key={item.title}
                className="min-w-[260px] sm:min-w-0 snap-start p-5 rounded-2xl bg-white border border-slate-200 shadow-xs hover:shadow-md transition"
              >
                <span className={`inline-block px-2.5 py-0.5 rounded-full text-[11px] font-extrabold border ${item.color}`}>
                  {item.badge}
                </span>
                <h3 className="text-base font-extrabold text-slate-900 mt-3">{item.title}</h3>
                <div className="text-xs font-semibold text-cyan-700 mt-0.5">{item.subtitle}</div>
                <p className="text-xs text-slate-600 mt-2 leading-relaxed">{item.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Platform Modules Section */}
      <section id="modules" className="py-14 sm:py-20 bg-white border-b border-slate-200">
        <div className="max-w-7xl mx-auto px-5 sm:px-6 lg:px-8">
          <div className="text-center max-w-2xl mx-auto mb-8 sm:mb-14">
            <span className="text-[11px] sm:text-xs font-bold uppercase tracking-wider text-cyan-700">
              Complete Healthcare Suite
            </span>
            <h2 className="text-xl sm:text-4xl font-extrabold text-slate-900 mt-2 leading-snug">
              Everything Your Hospital Needs
            </h2>
            <p className="text-sm sm:text-base text-slate-600 mt-2.5">
              One unified operating system for clinical care, billing, lab, and pharmacy.
            </p>
            <p className="sm:hidden text-xs text-slate-500 mt-1.5">Swipe to browse modules &rarr;</p>
          </div>

          <div className="flex sm:grid sm:grid-cols-2 lg:grid-cols-4 gap-4 sm:gap-6 overflow-x-auto sm:overflow-visible snap-x snap-mandatory no-scrollbar pb-2 -mx-5 px-5 sm:mx-0 sm:px-0">
            {MODULES.map((m) => {
              const Icon = m.icon;
              return (
                <div
                  key={m.title}
                  className="min-w-[260px] sm:min-w-0 snap-start p-5 sm:p-6 rounded-2xl bg-slate-50 border border-slate-200 hover:bg-white hover:border-cyan-300 hover:shadow-md transition"
                >
                  <div className="w-11 h-11 rounded-xl bg-cyan-50 border border-cyan-100 text-cyan-700 flex items-center justify-center mb-4">
                    <Icon className="w-5 h-5" />
                  </div>
                  <h3 className="text-sm font-bold text-slate-900">{m.title}</h3>
                  <p className="text-xs text-slate-600 mt-2 leading-relaxed">{m.desc}</p>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* How Onboarding Works */}
      <section id="how-it-works" className="py-20 bg-slate-50 border-b border-slate-200">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center max-w-2xl mx-auto mb-14">
            <span className="text-xs font-bold uppercase tracking-wider text-cyan-700">
              Fast Enterprise Onboarding
            </span>
            <h2 className="text-2xl sm:text-4xl font-extrabold text-slate-900 mt-1.5">
              From First Demo to Full Hospital Go-Live
            </h2>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            {ONBOARDING_STEPS.map((item) => {
              const Icon = item.icon;
              return (
                <div
                  key={item.step}
                  className="p-6 rounded-2xl bg-white border border-slate-200 shadow-sm relative"
                >
                  <div className="flex items-center justify-between mb-4">
                    <div className="w-10 h-10 rounded-xl bg-cyan-50 border border-cyan-100 text-cyan-700 flex items-center justify-center">
                      <Icon className="w-5 h-5" />
                    </div>
                    <span className="text-2xl font-black text-slate-200">{item.step}</span>
                  </div>
                  <h3 className="text-base font-bold text-slate-900">{item.title}</h3>
                  <p className="text-xs text-slate-600 mt-2 leading-relaxed">{item.desc}</p>
                </div>
              );
            })}
          </div>
        </div>
      </section>

      {/* Subscription Pricing Section */}
      <section id="pricing" className="py-14 sm:py-20 bg-white border-b border-slate-200">
        <div className="max-w-7xl mx-auto px-5 sm:px-6 lg:px-8">
          <div className="text-center max-w-2xl mx-auto mb-8 sm:mb-14">
            <span className="text-[11px] sm:text-xs font-bold uppercase tracking-wider text-cyan-700">
              Flexible SaaS Subscriptions
            </span>
            <h2 className="text-xl sm:text-4xl font-extrabold text-slate-900 mt-2 leading-snug">
              Plans for Clinics to Hospital Chains
            </h2>
            <p className="text-sm sm:text-base text-slate-600 mt-2.5">
              Transparent monthly pricing with dedicated onboarding and cloud hosting.
            </p>
            <p className="sm:hidden text-xs text-slate-500 mt-1.5">Swipe to compare plans &rarr;</p>
          </div>

          {loadingPlans ? (
            <div className="flex items-center justify-center py-8 text-slate-500 gap-2 text-sm">
              <Loader2 className="w-4 h-4 animate-spin text-cyan-600" />
              <span>Loading subscription plans...</span>
            </div>
          ) : plans.length > 0 ? (
            <div className="flex md:grid md:grid-cols-2 lg:grid-cols-4 gap-4 sm:gap-6 overflow-x-auto md:overflow-visible snap-x snap-mandatory no-scrollbar pb-2 -mx-5 px-5 md:mx-0 md:px-0">
              {plans.map((plan, idx) => {
                const isFeatured = plan.tier === 'PROFESSIONAL' || idx === 2;
                const priceNum = Number(plan.price_amount || 0);
                return (
                  <div
                    key={plan.id}
                    className={`min-w-[275px] md:min-w-0 snap-start p-5 sm:p-6 rounded-2xl border flex flex-col justify-between ${
                      isFeatured
                        ? 'bg-slate-900 text-white border-cyan-500 shadow-xl ring-1 ring-cyan-500/40'
                        : 'bg-slate-50 text-slate-900 border-slate-200'
                    }`}
                  >
                    <div>
                      <div className="flex items-center justify-between">
                        <span
                          className={`text-xs font-bold uppercase tracking-wider ${
                            isFeatured ? 'text-cyan-300' : 'text-cyan-700'
                          }`}
                        >
                          {plan.tier}
                        </span>
                        {isFeatured && (
                          <span className="px-2.5 py-0.5 rounded-full bg-cyan-500/20 text-cyan-200 text-[10px] font-bold">
                            Most Popular
                          </span>
                        )}
                      </div>
                      <h3 className="text-xl font-extrabold mt-2">{plan.name}</h3>
                      <div className="mt-4 flex items-baseline gap-1">
                        {priceNum > 0 ? (
                          <>
                            <span className="text-3xl font-black">
                              &#8377;{priceNum.toLocaleString('en-IN')}
                            </span>
                            <span className={`text-xs ${isFeatured ? 'text-slate-400' : 'text-slate-500'}`}>
                              / month
                            </span>
                          </>
                        ) : (
                          <span className="text-3xl font-black">Custom</span>
                        )}
                      </div>
                      {plan.description && (
                        <p className={`text-xs mt-3 leading-relaxed ${isFeatured ? 'text-slate-300' : 'text-slate-600'}`}>
                          {plan.description}
                        </p>
                      )}
                      <ul className="mt-6 space-y-2.5 text-xs">
                        <li className="flex items-center gap-2">
                          <CheckCircle2 className="w-4 h-4 text-cyan-500 shrink-0" />
                          <span>Up to <strong>{plan.max_branches}</strong> hospital branches</span>
                        </li>
                        <li className="flex items-center gap-2">
                          <CheckCircle2 className="w-4 h-4 text-cyan-500 shrink-0" />
                          <span>Up to <strong>{plan.max_users}</strong> staff accounts</span>
                        </li>
                        <li className="flex items-center gap-2">
                          <CheckCircle2 className="w-4 h-4 text-cyan-500 shrink-0" />
                          <span>Up to <strong>{plan.max_beds}</strong> inpatient beds</span>
                        </li>
                        <li className="flex items-center gap-2">
                          <CheckCircle2 className="w-4 h-4 text-cyan-500 shrink-0" />
                          <span>Dedicated branded hospital &amp; patient portal</span>
                        </li>
                      </ul>
                    </div>

                    <Link
                      to={`/request-demo?plan=${encodeURIComponent(plan.name)}`}
                      className={`mt-7 w-full py-3 px-4 rounded-xl text-center text-xs font-bold transition ${
                        isFeatured
                          ? 'bg-cyan-500 hover:bg-cyan-400 text-slate-950'
                          : 'bg-slate-900 hover:bg-slate-800 text-white'
                      }`}
                    >
                      Request a Demo
                    </Link>
                  </div>
                );
              })}
            </div>
          ) : (
            <div className="text-center">
              <Link
                to="/request-demo"
                className="inline-flex items-center gap-2 px-6 py-3 rounded-xl bg-cyan-600 text-white font-semibold text-sm hover:bg-cyan-700 transition"
              >
                <span>Request a Custom Quote &amp; Demo</span>
                <ArrowRight className="w-4 h-4" />
              </Link>
            </div>
          )}
        </div>
      </section>

      {/* Security & Compliance Section */}
      <section id="security" className="py-16 bg-slate-900 text-white">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="grid grid-cols-1 md:grid-cols-3 gap-6">
            <div className="p-6 rounded-2xl bg-white/5 border border-white/10">
              <Layers className="w-6 h-6 text-cyan-400 mb-3" />
              <h3 className="text-sm font-bold">Database-Level Tenant Isolation</h3>
              <p className="text-xs text-slate-300 mt-1.5 leading-relaxed">
                Every hospital&apos;s clinical, billing, and HR records are protected by PostgreSQL Row-Level Security (RLS)
                and server-verified membership checks.
              </p>
            </div>
            <div className="p-6 rounded-2xl bg-white/5 border border-white/10">
              <Globe2 className="w-6 h-6 text-cyan-400 mb-3" />
              <h3 className="text-sm font-bold">ABDM &amp; National Digital Health Ready</h3>
              <p className="text-xs text-slate-300 mt-1.5 leading-relaxed">
                Built-in ABHA verification, QR code linking, consent artifacts, and NRCeS FHIR R4 bundles with
                per-hospital HFR/HIP credentials.
              </p>
            </div>
            <div className="p-6 rounded-2xl bg-white/5 border border-white/10">
              <ShieldCheck className="w-6 h-6 text-cyan-400 mb-3" />
              <h3 className="text-sm font-bold">Multi-Hospital Staff &amp; Governance</h3>
              <p className="text-xs text-slate-300 mt-1.5 leading-relaxed">
                Visiting doctors and executives can switch between authorized hospitals seamlessly while each hospital
                controls its own roles and audit trail.
              </p>
            </div>
          </div>

          {/* Bottom Enterprise CTA Banner */}
          <div className="mt-10 sm:mt-14 p-6 sm:p-10 rounded-3xl bg-gradient-to-r from-cyan-600 to-blue-700 text-center">
            <h2 className="text-xl sm:text-3xl font-extrabold !text-white">
              Ready to Modernize Your Hospital Operations?
            </h2>
            <p className="text-sm !text-cyan-50 mt-2 max-w-xl mx-auto">
              Book a live 30-minute walkthrough of Merugu tailored to your clinical departments, billing desk, and management team.
            </p>
            <div className="mt-6">
              <Link
                to="/request-demo"
                className="inline-flex w-full sm:w-auto items-center justify-center gap-2 px-7 py-3.5 rounded-xl bg-white hover:bg-slate-100 text-slate-900 font-bold text-sm shadow-lg transition"
              >
                <span>Request a Demo</span>
                <ArrowRight className="w-4 h-4" />
              </Link>
            </div>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="bg-slate-950 text-slate-400 py-10 border-t border-slate-800 mt-auto">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 flex flex-col sm:flex-row items-center justify-between gap-4 text-xs">
          <div className="flex items-center gap-2.5">
            <div className="w-7 h-7 rounded-lg bg-cyan-600 text-white flex items-center justify-center font-black text-sm">
              M
            </div>
            <span className="font-bold text-white">Merugu</span>
            <span>&mdash; Multi-Tenant Hospital Management Cloud</span>
          </div>
          <div className="flex flex-wrap items-center gap-5">
            <Link to="/request-demo" className="hover:text-white transition">
              Request a Demo
            </Link>
            <Link to="/staff/login" className="hover:text-white transition">
              Customer Sign In
            </Link>
            <Link to="/patient/login" className="hover:text-white transition">
              Patient Portal
            </Link>
          </div>
        </div>
      </footer>
    </div>
  );
};
