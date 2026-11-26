import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { ShieldAlert, Lock, Mail, ArrowLeft, AlertCircle, Loader2, Hospital, CheckCircle2 } from 'lucide-react';
import { supabase } from '../../services/supabase';
import { authService, rbacService } from '../../services/api';
import { Modal } from '../../components/common/Modal';
import { parseApiError } from '../../utils/errorHandler';
import { useTranslation } from 'react-i18next';
import { LanguageSelector } from '../../components/common/LanguageSelector';

export const StaffLoginPage: React.FC = () => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [selectedCategory, setSelectedCategory] = useState<string>('ALL');

  // Password Recovery State
  const [isRecoveryOpen, setIsRecoveryOpen] = useState(false);
  const [recoveryEmail, setRecoveryEmail] = useState('');
  const [recoverySent, setRecoverySent] = useState(false);
  const [recoveryLoading, setRecoveryLoading] = useState(false);
  const [recoveryError, setRecoveryError] = useState<string | null>(null);

  const handlePasswordRecovery = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanEmail = recoveryEmail.trim().toLowerCase();
    if (!cleanEmail) {
      setRecoveryError('Please enter a valid registered hospital email address.');
      return;
    }

    try {
      setRecoveryLoading(true);
      setRecoveryError(null);
      await rbacService.requestPasswordRecovery(cleanEmail);

      try {
        await supabase.auth.resetPasswordForEmail(cleanEmail, {
          redirectTo: `${window.location.origin}/reset-password`,
        });
      } catch (sbErr) {
        console.warn('Supabase password reset warning:', sbErr);
      }

      setRecoverySent(true);
    } catch (err: any) {
      setRecoveryError(parseApiError(err).message);
    } finally {
      setRecoveryLoading(false);
    }
  };

  const handleStaffLogin = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);
    setLoading(true);

    try {
      const { data, error } = await supabase.auth.signInWithPassword({
        email: email.trim(),
        password,
      });

      if (error) {
        setErrorMessage(parseApiError(error).message);
        setLoading(false);
        return;
      }

      if (data.session) {
        // Clear any previous user's active hospital selection before resolving this staff member's hospital(s)
        localStorage.removeItem('hms_active_hospital_id');

        // Enforce Server-Side Role, Hospital Membership, and Staff Verification
        try {
          const profile = await authService.getCurrentUser();

          if (!profile.is_initialized || profile.role === 'PATIENT') {
            await supabase.auth.signOut();
            setErrorMessage(
              'Access denied: This email is registered as a Patient. Please use the Patient Portal.'
            );
            setLoading(false);
            return;
          }

          if (profile.staff_profile && profile.staff_profile.status !== 'ACTIVE') {
            await supabase.auth.signOut();
            setErrorMessage(
              `Your staff account status is ${profile.staff_profile.status}. Contact your Hospital Administrator.`
            );
            setLoading(false);
            return;
          }

          // Multi-Tenant SaaS Routing:
          // 1. Platform Super Admin -> SaaS Platform Control Center
          if (profile.is_platform_super_admin || profile.role === 'PLATFORM_SUPER_ADMIN') {
            navigate('/platform-admin');
            return;
          }

          // 2. Staff belonging to multiple hospitals -> Hospital Selector
          if (profile.requires_hospital_selection || (profile.memberships && profile.memberships.length > 1)) {
            navigate('/select-hospital');
            return;
          }

          // 3. Single-hospital staff -> lock active hospital context and route to role workspace
          if (profile.active_hospital?.id) {
            localStorage.setItem('hms_active_hospital_id', profile.active_hospital.id);
          } else if (profile.memberships && profile.memberships.length === 1) {
            localStorage.setItem('hms_active_hospital_id', profile.memberships[0].hospital_id);
          }

          if (profile.role === 'DOCTOR' || profile.role === 'MEDICAL_DIRECTOR') {
            navigate('/staff/doctor-workspace');
          } else if (profile.role === 'LAB_TECHNICIAN') {
            navigate('/staff/laboratory');
          } else if (profile.role === 'RADIOLOGY_TECHNICIAN' || profile.role === 'RADIOLOGIST') {
            navigate('/staff/radiology');
          } else if (profile.role === 'PHARMACIST') {
            navigate('/staff/pharmacy');
          } else if (profile.role === 'FINANCE_MANAGER' || profile.role === 'ACCOUNTANT') {
            navigate('/staff/profit-loss');
          } else if (profile.role === 'INSURANCE_COORDINATOR') {
            navigate('/staff/insurance');
          } else if (profile.role === 'BILLING_EXECUTIVE' || profile.role === 'CASHIER') {
            navigate('/staff/billing?tab=invoices');
          } else if (profile.role === 'AUDITOR') {
            navigate('/staff/settings-audit');
          } else if (profile.role === 'HOSPITAL_ADMIN') {
            navigate('/staff/reports?tab=FINANCE');
          } else if (profile.role === 'SUPER_ADMIN' || profile.role === 'BRANCH_MANAGER') {
            navigate('/staff/branch-manager');
          } else if (profile.role === 'DEPARTMENT_HEAD') {
            navigate('/staff/department-head');
          } else if (profile.role === 'HR_MANAGER') {
            navigate('/staff/hr-management');
          } else if (profile.role === 'INVENTORY_MANAGER' || profile.role === 'PROCUREMENT_OFFICER') {
            navigate('/staff/inventory');
          } else if (profile.role === 'INVESTMENT_MANAGER') {
            navigate('/staff/investments');
          } else if (profile.role === 'NURSE') {
            navigate('/staff/nurse-workspace?tab=patients');
          } else {
            navigate('/staff/dashboard');
          }
        } catch (apiErr: any) {
          // If server error or offline mode, allow local development fallback
          console.warn('Backend staff role check could not be completed:', apiErr);
          const lowerEmail = email.toLowerCase();
          if (lowerEmail.includes('doctor') || lowerEmail.includes('medical.director') || lowerEmail.includes('bhaskar') || lowerEmail.includes('surgeon') || lowerEmail.includes('anesthesia')) {
            navigate('/staff/doctor-workspace');
          } else if (lowerEmail.includes('nurse')) {
            navigate('/staff/nurse-workspace?tab=patients');
          } else if (lowerEmail.includes('investment')) {
            navigate('/staff/investments');
          } else if (lowerEmail.includes('radiology')) {
            navigate('/staff/radiology');
          } else if (lowerEmail.includes('inventory') || lowerEmail.includes('procurement')) {
            navigate('/staff/inventory');
          } else if (lowerEmail.includes('insurance')) {
            navigate('/staff/insurance');
          } else {
            navigate('/staff/dashboard');
          }
        }
      }
    } catch (err: any) {
      setErrorMessage(err.message || 'An unexpected error occurred during staff login.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-800 flex flex-col justify-center items-center px-4 py-12 relative overflow-hidden">
      {/* Background glow */}
      <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-96 h-96 bg-cyan-100/70 rounded-full blur-3xl pointer-events-none" />

      <div className="w-full max-w-2xl relative z-10">
        <div className="flex items-center justify-between mb-6">
          <Link
            to="/"
            className="inline-flex items-center gap-2 text-xs text-slate-600 hover:text-slate-900 transition font-medium"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>{t('common.back', 'Back to HMS Home')}</span>
          </Link>
          <LanguageSelector variant="compact" />
        </div>

        <div className="p-5 sm:p-8 rounded-2xl bg-white border border-slate-200 shadow-xl">
          {/* Portal Switcher: Staff vs Patient */}
          <div className="grid grid-cols-2 gap-1.5 p-1 rounded-xl bg-slate-100 border border-slate-200 mb-6">
            <div className="py-2 px-3 rounded-lg bg-white text-slate-900 font-bold text-xs text-center shadow-xs">
              Hospital Staff Portal
            </div>
            <Link
              to="/patient/login"
              className="py-2 px-3 rounded-lg text-slate-600 hover:text-slate-900 font-semibold text-xs text-center transition"
            >
              Patient Portal
            </Link>
          </div>

          <div className="text-center mb-6">
            <div className="w-12 h-12 rounded-xl bg-cyan-50 border border-cyan-200 text-cyan-700 flex items-center justify-center mx-auto mb-4 shadow-sm">
              <Hospital className="w-6 h-6" />
            </div>
            <div className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-cyan-50 border border-cyan-200 text-[11px] font-semibold text-cyan-800 mb-2">
              <ShieldAlert className="w-3.5 h-3.5 text-cyan-600" />
              <span>{t('auth.staffGateway', 'Multi-Hospital Staff Gateway')}</span>
            </div>
            <h2 className="text-2xl font-bold text-slate-900 tracking-tight">{t('auth.login', 'Staff Authentication')}</h2>
            <p className="text-xs text-slate-500 mt-1">
              {t('auth.staffSpecialist', 'Sign in with your hospital staff email — your workspace automatically routes to your assigned hospital(s)')}
            </p>
          </div>

          {/* Quick Demo Accounts Selector (Sample Hospital Tenant) */}
          <div className="mb-6 p-4 rounded-xl bg-slate-50 border border-slate-200 shadow-sm">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-1.5 mb-3">
              <div className="flex items-center gap-2 flex-wrap">
                <span className="w-2 h-2 rounded-full bg-cyan-500 animate-pulse"></span>
                <span className="text-xs font-bold text-slate-800 uppercase tracking-wider">
                  Demo Hospital Staff (AURA Multi-Specialty)
                </span>
                <span className="px-1.5 py-0.5 rounded text-[10px] font-semibold bg-cyan-100 border border-cyan-200 text-cyan-800">
                  20 Accounts
                </span>
              </div>
              <div className="text-[11px] text-slate-500 font-mono flex items-center gap-1">
                <span>Password:</span>
                <code className="text-cyan-800 bg-white px-1.5 py-0.5 rounded border border-slate-200 font-semibold">HospitalDemo@123</code>
              </div>
            </div>

            {/* Category Filter Tabs */}
            <div className="flex flex-wrap gap-1 mb-2.5 pb-2 border-b border-slate-200 text-[11px]">
              {[
                { key: 'ALL', label: 'All Roles (19)' },
                { key: 'CLINICAL', label: 'Doctors & Nursing (6)' },
                { key: 'EXECUTIVE', label: 'Executive (3)' },
                { key: 'DIAGNOSTICS', label: 'Diagnostics & Pharm (4)' },
                { key: 'FINANCE', label: 'Finance & Billing (4)' },
                { key: 'OPERATIONS', label: 'Operations & HR (3)' },
              ].map((tab) => (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => setSelectedCategory(tab.key)}
                  className={`px-2 py-0.5 rounded-md font-medium transition ${selectedCategory === tab.key
                      ? 'bg-cyan-100 text-cyan-900 border border-cyan-300 shadow-sm font-semibold'
                      : 'bg-white text-slate-600 border border-slate-200 hover:text-slate-900 hover:bg-slate-50'
                    }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>

            {/* Accounts Grid */}
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-1.5 max-h-64 overflow-y-auto pr-1 custom-scrollbar">
              {[
                { label: '👑 Super Admin', role: 'System & ABDM Super Admin', category: ['EXECUTIVE'], email: 'admin.demo@aurahospital.com' },
                { label: '🏛️ Hospital Admin', role: 'Hospital Network Admin', category: ['EXECUTIVE'], email: 'hospital.admin@aurahospital.com' },
                { label: '🏢 Branch Manager', role: 'Branch Operations', category: ['EXECUTIVE'], email: 'branch.manager@aurahospital.com' },
                { label: '🩺 Dr. Bhaskar (Medical Dir)', role: 'General & Lap Surgery', category: ['EXECUTIVE', 'CLINICAL'], email: 'medical.director@aurahospital.com' },
                { label: '👨‍⚕️ Dr. Ananya (Physician)', role: 'Internal Medicine', category: ['CLINICAL'], email: 'doctor.demo@aurahospital.com' },
                { label: '🫀 Dr. Alok (Lead Surgeon)', role: 'Chief Cardio Surgeon', category: ['CLINICAL'], email: 'surgeon.drsharma@hospital.com' },
                { label: '💉 Dr. Priya (Anesthetist)', role: 'Critical Care & Anesthesia', category: ['CLINICAL'], email: 'anesthesia.drpriya@hospital.com' },
                { label: '🎖️ Dr. Sanjay (Dept Head)', role: 'Interventional Cardiology', category: ['CLINICAL'], email: 'dept.head@aurahospital.com' },
                { label: '👩‍⚕️ Nurse Mary', role: 'Head Nursing Officer', category: ['CLINICAL'], email: 'nurse.demo@aurahospital.com' },
                { label: '🔬 Lab Tech', role: 'Pathology & Lab', category: ['DIAGNOSTICS'], email: 'lab.demo@aurahospital.com' },
                { label: '🩻 Radiology Tech', role: 'Imaging & Scans', category: ['DIAGNOSTICS'], email: 'radiology.demo@aurahospital.com' },
                { label: '💊 Pharmacist', role: 'Formulary & Dispensary', category: ['DIAGNOSTICS'], email: 'pharmacist.demo@aurahospital.com' },
                { label: '📦 Inventory Mgr', role: 'Materials & Stock', category: ['DIAGNOSTICS'], email: 'inventory.demo@aurahospital.com' },
                { label: '💼 Finance Mgr', role: 'Finance & Accounting Head', category: ['FINANCE'], email: 'finance.manager@aurahospital.com' },
                { label: '💳 Billing & Cashier Exec', role: 'Patient Billing & Cash Desk', category: ['FINANCE'], email: 'billing.demo@aurahospital.com' },
                { label: '📈 Investment Mgr', role: 'Treasury & Yields', category: ['FINANCE'], email: 'investment.demo@aurahospital.com' },
                { label: '📑 Insurance Coord', role: 'TPA & Cashless Claims', category: ['FINANCE'], email: 'insurance.demo@aurahospital.com' },
                { label: '📋 Receptionist', role: 'Front Desk Lead', category: ['OPERATIONS'], email: 'receptionist.demo@aurahospital.com' },
                { label: '🛍️ Procurement', role: 'Vendor & Purchasing', category: ['OPERATIONS'], email: 'procurement.demo@aurahospital.com' },
                { label: '👥 HR Manager', role: 'Human Resources & Roster', category: ['OPERATIONS'], email: 'hr.manager@aurahospital.com' },
              ]
                .filter((acc) => selectedCategory === 'ALL' || acc.category.includes(selectedCategory))
                .map((acc) => (
                  <button
                    key={acc.email}
                    type="button"
                    onClick={() => {
                      setEmail(acc.email);
                      setPassword('HospitalDemo@123');
                    }}
                    className={`px-2 py-1.5 rounded-lg text-left border transition flex items-center justify-between ${email === acc.email
                        ? 'bg-cyan-50 border-cyan-500 text-cyan-900 shadow-sm'
                        : 'bg-white border-slate-200 text-slate-700 hover:border-slate-300 hover:bg-slate-50'
                      }`}
                    title={`${acc.label} (${acc.role}): ${acc.email}`}
                  >
                    <div className="truncate">
                      <div className="text-[11px] font-semibold truncate leading-tight text-slate-900">{acc.label}</div>
                      <div className="text-[9px] text-slate-500 truncate leading-tight mt-0.5">{acc.role}</div>
                    </div>
                    {email === acc.email && <CheckCircle2 className="w-3.5 h-3.5 text-cyan-600 shrink-0 ml-1" />}
                  </button>
                ))}
            </div>
          </div>

          {errorMessage && (
            <div className="mb-6 p-3.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-start gap-2.5">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5 text-rose-500" />
              <span className="leading-relaxed">{errorMessage}</span>
            </div>
          )}

          <form onSubmit={handleStaffLogin} className="space-y-4">
            <div>
              <label htmlFor="staff-login-email" className="block text-xs font-semibold text-slate-700 mb-1">
                {t('auth.staffEmail', 'Official Staff Email')}
              </label>
              <div className="relative">
                <Mail className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                <input
                  type="email"
                  id="staff-login-email"
                  name="email"
                  autoComplete="username"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="staff.name@yourhospital.com"
                  className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-cyan-600 focus:ring-2 focus:ring-cyan-500/15 transition"
                />
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <label htmlFor="staff-login-password" className="block text-xs font-semibold text-slate-700">
                  {t('auth.password', 'Password')}
                </label>
                <button
                  type="button"
                  onClick={() => {
                    setRecoveryEmail(email.trim());
                    setRecoveryError(null);
                    setRecoverySent(false);
                    setIsRecoveryOpen(true);
                  }}
                  className="text-xs text-cyan-700 hover:text-cyan-800 transition font-medium"
                >
                  {t('auth.forgotPassword', 'Forgot Password?')}
                </button>
              </div>
              <div className="relative">
                <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                <input
                  type="password"
                  id="staff-login-password"
                  name="password"
                  autoComplete="current-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="••••••••"
                  className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-cyan-600 focus:ring-2 focus:ring-cyan-500/15 transition"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full py-3 px-4 rounded-xl bg-gradient-to-r from-cyan-600 to-blue-600 hover:from-cyan-700 hover:to-blue-700 disabled:opacity-50 text-white font-semibold text-sm transition flex items-center justify-center gap-2 shadow-md shadow-cyan-600/20 mt-6"
            >
              {loading ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>{t('auth.signingIn', 'Verifying Credentials & Permissions...')}</span>
                </>
              ) : (
                <span>{t('auth.accessStaff', 'Access Staff System')}</span>
              )}
            </button>
          </form>

          <div className="mt-8 pt-6 border-t border-slate-200 text-center space-y-2.5">
            <p className="text-[11px] text-slate-500 leading-relaxed">
              Staff from any registered hospital can sign in above. Multi-hospital doctors and executives will be prompted to select their active hospital after login.
            </p>
            <div className="text-xs text-slate-600">
              Onboarding a new hospital or clinic?{' '}
              <Link
                to="/register-hospital"
                className="font-semibold text-cyan-700 hover:text-cyan-800 underline underline-offset-2 transition"
              >
                Register Your Hospital
              </Link>
            </div>
          </div>
        </div>
      </div>

      {/* Password Recovery Modal */}
      {isRecoveryOpen && (
        <Modal
          isOpen={isRecoveryOpen}
          onClose={() => {
            setIsRecoveryOpen(false);
            setRecoverySent(false);
            setRecoveryError(null);
          }}
          title="Staff Account Recovery & Password Reset"
        >
          {recoverySent ? (
            <div className="text-center py-6 space-y-3">
              <div className="w-12 h-12 rounded-full bg-emerald-500/10 text-emerald-400 border border-emerald-500/30 flex items-center justify-center mx-auto">
                <CheckCircle2 className="w-6 h-6" />
              </div>
              <h3 className="text-base font-bold text-white">Recovery Instructions Dispatched</h3>
              <p className="text-xs text-slate-300 max-w-sm mx-auto leading-relaxed">
                If an active account exists for <span className="text-cyan-400 font-mono">{recoveryEmail}</span>, a secure password reset link has been dispatched to that inbox.
              </p>
              <button
                type="button"
                onClick={() => {
                  setIsRecoveryOpen(false);
                  setRecoverySent(false);
                }}
                className="mt-4 px-4 py-2 bg-slate-800 hover:bg-slate-700 text-white rounded-lg text-xs font-semibold"
              >
                Return to Login
              </button>
            </div>
          ) : (
            <form onSubmit={handlePasswordRecovery} className="space-y-4">
              <p className="text-xs text-slate-400 leading-relaxed">
                Enter your registered hospital email address to receive secure instructions to reset your password.
              </p>

              {recoveryError && (
                <div className="p-3 bg-rose-500/10 border border-rose-500/20 text-rose-300 text-xs rounded-lg">
                  {recoveryError}
                </div>
              )}

              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1">
                  Registered Staff Email
                </label>
                <div className="relative">
                  <Mail className="w-4 h-4 text-slate-500 absolute left-3 top-3" />
                  <input
                    type="email"
                    required
                    value={recoveryEmail}
                    onChange={(e) => setRecoveryEmail(e.target.value)}
                    placeholder="doctor.name@aurahospital.com"
                    className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-slate-950 border border-slate-800 text-sm text-white focus:outline-none focus:border-cyan-500"
                  />
                </div>
              </div>

              <div className="flex justify-end gap-3 pt-3 border-t border-slate-800">
                <button
                  type="button"
                  onClick={() => setIsRecoveryOpen(false)}
                  className="px-4 py-2 border border-slate-700 hover:bg-slate-800 text-slate-300 rounded-lg text-xs"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  disabled={recoveryLoading}
                  className="px-5 py-2 bg-cyan-600 hover:bg-cyan-500 text-slate-950 font-bold rounded-lg text-xs transition"
                >
                  {recoveryLoading ? 'Sending...' : 'Send Recovery Link'}
                </button>
              </div>
            </form>
          )}
        </Modal>
      )}
    </div>
  );
};