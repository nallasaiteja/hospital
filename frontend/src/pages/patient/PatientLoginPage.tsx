import React, { useState, useEffect } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { UserCheck, Lock, Mail, ArrowLeft, AlertCircle, Loader2, CheckCircle2 } from 'lucide-react';
import { supabase } from '../../services/supabase';
import { authService, rbacService } from '../../services/api';
import { Modal } from '../../components/common/Modal';
import { parseApiError } from '../../utils/errorHandler';
import { useTranslation } from 'react-i18next';
import { LanguageSelector } from '../../components/common/LanguageSelector';

export const PatientLoginPage: React.FC = () => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [email, setEmail] = useState('');
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  useEffect(() => {
    // If user arrived from Supabase password recovery email
    if (window.location.hash && (window.location.hash.includes('type=recovery') || window.location.hash.includes('access_token'))) {
      navigate(`/reset-password${window.location.hash}`, { replace: true });
      return;
    }

    // Explicitly reset fields on mount to prevent stale autofill
    setEmail('');
    setPassword('');
  }, [navigate]);

  // Recovery State
  const [isRecoveryOpen, setIsRecoveryOpen] = useState(false);
  const [recoveryEmail, setRecoveryEmail] = useState('');
  const [recoverySent, setRecoverySent] = useState(false);
  const [recoveryLoading, setRecoveryLoading] = useState(false);
  const [recoveryError, setRecoveryError] = useState<string | null>(null);

  const handlePasswordRecovery = async (e: React.FormEvent) => {
    e.preventDefault();
    const cleanEmail = recoveryEmail.trim().toLowerCase();
    if (!cleanEmail) {
      setRecoveryError('Please enter a valid registered email address.');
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

  const handleLogin = async (e: React.FormEvent) => {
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
      } else if (data.session) {
        // Query backend to verify profile initialization
        try {
          const profile = await authService.getCurrentUser();
          if (!profile.is_initialized) {
            // Lazy-initialize patient profile if missing
            await authService.initPatientProfile({
              gender: 'OTHER',
            });
          }
        } catch (apiErr) {
          console.warn('Could not sync profile during login, continuing with active session:', apiErr);
        }
        navigate('/patient/dashboard');
      }
    } catch (err: any) {
      setErrorMessage(err.message || 'An unexpected error occurred during login.');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-800 flex flex-col justify-center items-center px-4 py-12 relative overflow-hidden">
      {/* Background glow */}
      <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-96 h-96 bg-teal-100/70 rounded-full blur-3xl pointer-events-none" />

      <div className="w-full max-w-md relative z-10">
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
            <Link
              to="/staff/login"
              className="py-2 px-3 rounded-lg text-slate-600 hover:text-slate-900 font-semibold text-xs text-center transition"
            >
              Hospital Staff Portal
            </Link>
            <div className="py-2 px-3 rounded-lg bg-white text-slate-900 font-bold text-xs text-center shadow-xs">
              Patient Portal
            </div>
          </div>

          <div className="text-center mb-8">
            <div className="w-12 h-12 rounded-xl bg-teal-50 border border-teal-200 text-teal-700 flex items-center justify-center mx-auto mb-4 shadow-sm">
              <UserCheck className="w-6 h-6" />
            </div>
            <h2 className="text-2xl font-bold text-slate-900 tracking-tight">{t('navigation.patientPortal', 'Patient Portal Login')}</h2>
            <p className="text-xs text-slate-500 mt-1">
              {t('common.patientPortalDesc', 'Access your medical records, appointment schedules, and digital prescriptions')}
            </p>
          </div>

          {errorMessage && (
            <div className="mb-6 p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5 text-rose-500" />
              <span>{errorMessage}</span>
            </div>
          )}

          <form onSubmit={handleLogin} className="space-y-4" autoComplete="off">
            {/* Hidden dummy fields to neutralize aggressive browser autofill */}
            <input type="text" style={{ display: 'none' }} tabIndex={-1} aria-hidden="true" readOnly />
            <input type="password" style={{ display: 'none' }} tabIndex={-1} aria-hidden="true" readOnly />

            <div>
              <label htmlFor="patient-login-email" className="block text-xs font-semibold text-slate-700 mb-1">
                {t('auth.patientEmail', 'Email Address')}
              </label>
              <div className="relative">
                <Mail className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                <input
                  type="email"
                  id="patient-login-email"
                  name="patient_portal_user_email"
                  autoComplete="off"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder="Enter your registered email"
                  className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-500/15 transition"
                />
              </div>
            </div>

            <div>
              <div className="flex items-center justify-between mb-1">
                <label htmlFor="patient-login-password" className="block text-xs font-semibold text-slate-700">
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
                  className="text-xs text-teal-700 hover:text-teal-800 transition font-medium"
                >
                  {t('auth.forgotPassword', 'Forgot?')}
                </button>
              </div>
              <div className="relative">
                <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                <input
                  type="password"
                  id="patient-login-password"
                  name="patient_portal_user_secret"
                  autoComplete="new-password"
                  required
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="Enter your password"
                  className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-500/15 transition"
                />
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full py-3 px-4 rounded-xl bg-teal-600 hover:bg-teal-700 disabled:opacity-50 text-white font-semibold text-sm transition flex items-center justify-center gap-2 shadow-md shadow-teal-600/20 mt-6"
            >
              {loading ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  <span>{t('auth.signingIn', 'Signing in...')}</span>
                </>
              ) : (
                <span>{t('auth.login', 'Sign In as Patient')}</span>
              )}
            </button>
          </form>

          <div className="mt-8 pt-6 border-t border-slate-200 text-center text-xs text-slate-500">
            <span>Don't have a patient account yet? </span>
            <Link to="/patient/register" className="text-teal-700 font-semibold hover:underline">
              Create an account
            </Link>
          </div>
        </div>
      </div>

      {/* Recovery Modal */}
      {isRecoveryOpen && (
        <Modal
          isOpen={isRecoveryOpen}
          onClose={() => {
            setIsRecoveryOpen(false);
            setRecoverySent(false);
            setRecoveryError(null);
          }}
          title="Patient Password Recovery"
        >
          {recoverySent ? (
            <div className="text-center py-6 space-y-3">
              <div className="w-12 h-12 rounded-full bg-teal-50 text-teal-700 border border-teal-200 flex items-center justify-center mx-auto">
                <CheckCircle2 className="w-6 h-6" />
              </div>
              <h3 className="text-base font-bold text-slate-900">Reset Link Dispatched</h3>
              <p className="text-xs text-slate-600 max-w-sm mx-auto">
                If an account exists for <span className="text-teal-700 font-mono font-semibold">{recoveryEmail}</span>, a secure password reset link has been dispatched.
              </p>
              <button
                type="button"
                onClick={() => {
                  setIsRecoveryOpen(false);
                  setRecoverySent(false);
                }}
                className="mt-4 px-4 py-2 bg-slate-800 hover:bg-slate-700 text-white rounded-lg text-xs font-semibold"
              >
                Back to Sign In
              </button>
            </div>
          ) : (
            <form onSubmit={handlePasswordRecovery} className="space-y-4">
              <p className="text-xs text-slate-400">
                Enter your registered patient email address to receive password reset instructions.
              </p>

              {recoveryError && (
                <div className="p-3 bg-rose-500/10 border border-rose-500/20 text-rose-300 text-xs rounded-lg">
                  {recoveryError}
                </div>
              )}

              <div>
                <label className="block text-xs font-semibold text-slate-300 mb-1">Email Address</label>
                <div className="relative">
                  <Mail className="w-4 h-4 text-slate-500 absolute left-3 top-3" />
                  <input
                    type="email"
                    required
                    value={recoveryEmail}
                    onChange={(e) => setRecoveryEmail(e.target.value)}
                    placeholder="patient@example.com"
                    className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-slate-900 border border-slate-700 text-sm text-white focus:outline-none focus:border-teal-500"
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
                  className="px-5 py-2 bg-teal-500 hover:bg-teal-400 text-slate-950 font-bold rounded-lg text-xs transition"
                >
                  {recoveryLoading ? 'Sending...' : 'Send Reset Link'}
                </button>
              </div>
            </form>
          )}
        </Modal>
      )}
    </div>
  );
};
