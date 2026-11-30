import React, { useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { UserCheck, Lock, Mail, User, Phone, ArrowLeft, AlertCircle, CheckCircle, Loader2 } from 'lucide-react';
import { supabase } from '../../services/supabase';
import { authService } from '../../services/api';
import { parseApiError } from '../../utils/errorHandler';
import { useTranslation } from 'react-i18next';
import { LanguageSelector } from '../../components/common/LanguageSelector';

export const PatientRegisterPage: React.FC = () => {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const [firstName, setFirstName] = useState('');
  const [lastName, setLastName] = useState('');
  const [email, setEmail] = useState('');
  const [phoneNumber, setPhoneNumber] = useState('');
  const [gender, setGender] = useState<'MALE' | 'FEMALE' | 'OTHER'>('MALE');
  const [bloodGroup, setBloodGroup] = useState('O+');
  const [password, setPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [loading, setLoading] = useState(false);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [successMessage, setSuccessMessage] = useState<string | null>(null);

  const NAME_REGEX = /^[A-Za-z]+(?:[ '\-][A-Za-z]+)*$/;
  const PHONE_REGEX = /^(?:\+91)?\d{10}$/;

  const handleRegister = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);
    setSuccessMessage(null);

    const trimmedFirstName = firstName.trim();
    const trimmedLastName = lastName.trim();
    const trimmedEmail = email.trim().toLowerCase();
    const trimmedPhone = phoneNumber.trim();

    if (!trimmedFirstName || !NAME_REGEX.test(trimmedFirstName)) {
      setErrorMessage(
        t(
          'register.invalidFirstName',
          'First Name must contain only letters (spaces, hyphens, or apostrophes allowed) and cannot include numbers or special characters.'
        )
      );
      return;
    }

    if (!trimmedLastName || !NAME_REGEX.test(trimmedLastName)) {
      setErrorMessage(
        t(
          'register.invalidLastName',
          'Last Name must contain only letters (spaces, hyphens, or apostrophes allowed) and cannot include numbers or special characters.'
        )
      );
      return;
    }

    if (trimmedPhone) {
      const compactPhone = trimmedPhone.replace(/[\s-]+/g, '');
      if (!PHONE_REGEX.test(compactPhone)) {
        setErrorMessage(
          t(
            'register.invalidPhone',
            'Please enter a valid 10-digit mobile number (e.g., 9876543210 or +91 98765 43210). Numbers with fewer or more than 10 digits or non-numeric characters are not allowed.'
          )
        );
        return;
      }
    }

    if (password !== confirmPassword) {
      setErrorMessage(t('register.passwordMismatch', 'Passwords do not match.'));
      return;
    }

    if (password.length < 8) {
      setErrorMessage(t('register.passwordTooShort', 'Password must be at least 8 characters.'));
      return;
    }

    setLoading(true);

    try {
      const { data, error } = await supabase.auth.signUp({
        email: trimmedEmail,
        password,
        options: {
          emailRedirectTo: `${window.location.origin}/patient/login`,
          data: {
            first_name: trimmedFirstName,
            last_name: trimmedLastName,
            phone_number: trimmedPhone,
            role: 'PATIENT',
          },
        },
      });

      if (error) {
        setErrorMessage(parseApiError(error).message);
      } else {
        // If user already exists in Supabase Auth, identities array is empty
        if (data.user && Array.isArray(data.user.identities) && data.user.identities.length === 0) {
          setErrorMessage('An account with this email address is already registered. Please sign in directly with your password.');
          return;
        }

        // If session exists immediately, initialize profile on backend
        if (data.session) {
          try {
            const patientRecord = await authService.initPatientProfile({
              first_name: trimmedFirstName,
              last_name: trimmedLastName,
              phone_number: trimmedPhone,
              gender: gender,
              blood_group: bloodGroup,
            });
            setSuccessMessage(`Account created successfully! Medical Record Number: ${patientRecord.medical_record_number}`);
            setTimeout(() => {
              navigate('/patient/dashboard');
            }, 2500);
            return;
          } catch (initErr) {
            console.warn('Backend profile initialization deferred to first login:', initErr);
          }
        }

        setSuccessMessage('Registration successful! Please check your email for verification, then proceed to sign in.');
        setTimeout(() => {
          navigate('/patient/login');
        }, 3000);
      }
    } catch (err: any) {
      setErrorMessage(parseApiError(err).message);
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 text-slate-800 flex flex-col justify-center items-center px-4 py-12 relative overflow-hidden">
      {/* Background glow */}
      <div className="absolute top-1/2 left-1/2 -translate-x-1/2 -translate-y-1/2 w-96 h-96 bg-teal-500/5 rounded-full blur-3xl pointer-events-none" />

      <div className="w-full max-w-lg relative z-10">
        <div className="flex items-center justify-between mb-6">
          <Link
            to="/"
            className="inline-flex items-center gap-2 text-xs text-slate-500 hover:text-slate-900 transition"
          >
            <ArrowLeft className="w-4 h-4" />
            <span>{t('register.backToHome', 'Back to HMS Home')}</span>
          </Link>
          <LanguageSelector variant="compact" />
        </div>

        <div className="p-5 sm:p-8 rounded-2xl bg-white border border-slate-200 shadow-xl">
          <div className="text-center mb-8">
            <div className="w-12 h-12 rounded-xl bg-teal-50 border border-teal-200 text-teal-600 flex items-center justify-center mx-auto mb-4">
              <UserCheck className="w-6 h-6" />
            </div>
            <h2 className="text-2xl font-bold text-slate-900 tracking-tight">{t('register.title', 'Patient Registration')}</h2>
            <p className="text-xs text-slate-500 mt-1">
              {t('register.subtitle', 'Create your patient account to book consultations and access private health records')}
            </p>
          </div>

          {errorMessage && (
            <div className="mb-6 p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-start gap-2">
              <AlertCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{errorMessage}</span>
            </div>
          )}

          {successMessage && (
            <div className="mb-6 p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-start gap-2">
              <CheckCircle className="w-4 h-4 shrink-0 mt-0.5" />
              <span>{successMessage}</span>
            </div>
          )}

          <form onSubmit={handleRegister} className="space-y-4" autoComplete="off">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="register-first-name" className="block text-xs font-semibold text-slate-700 mb-1">
                  {t('register.firstName', 'First Name')}
                </label>
                <div className="relative">
                  <User className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                  <input
                    type="text"
                    id="register-first-name"
                    name="firstName"
                    autoComplete="given-name"
                    required
                    value={firstName}
                    onChange={(e) => setFirstName(e.target.value)}
                    placeholder={t('register.firstNamePlaceholder', 'Aditi')}
                    className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-500/15 transition"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="register-last-name" className="block text-xs font-semibold text-slate-700 mb-1">
                  {t('register.lastName', 'Last Name')}
                </label>
                <div className="relative">
                  <User className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                  <input
                    type="text"
                    id="register-last-name"
                    name="lastName"
                    autoComplete="family-name"
                    required
                    value={lastName}
                    onChange={(e) => setLastName(e.target.value)}
                    placeholder={t('register.lastNamePlaceholder', 'Sharma')}
                    className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-500/15 transition"
                  />
                </div>
              </div>
            </div>

            <div>
              <label htmlFor="register-email" className="block text-xs font-semibold text-slate-700 mb-1">
                {t('register.email', 'Email Address')}
              </label>
              <div className="relative">
                <Mail className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                <input
                  type="email"
                  id="register-email"
                  name="email"
                  autoComplete="email"
                  required
                  value={email}
                  onChange={(e) => setEmail(e.target.value)}
                  placeholder={t('register.emailPlaceholder', 'aditi.sharma@example.com')}
                  className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-500/15 transition"
                />
              </div>
            </div>

            <div>
              <label htmlFor="register-phone" className="block text-xs font-semibold text-slate-700 mb-1">
                {t('register.phone', 'Phone Number')}
              </label>
              <div className="relative">
                <Phone className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                <input
                  type="tel"
                  id="register-phone"
                  name="phoneNumber"
                  autoComplete="tel"
                  data-lpignore="true"
                  maxLength={16}
                  value={phoneNumber}
                  onChange={(e) => setPhoneNumber(e.target.value)}
                  placeholder={t('register.phonePlaceholder', '9876543210 or +91 9876543210')}
                  className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-500/15 transition"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="register-gender" className="block text-xs font-semibold text-slate-700 mb-1">
                  {t('register.gender', 'Gender')}
                </label>
                <select
                  id="register-gender"
                  name="gender"
                  value={gender}
                  onChange={(e) => setGender(e.target.value as any)}
                  className="w-full px-3 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-500/15 transition"
                >
                  <option value="MALE">{t('register.genderMale', 'Male')}</option>
                  <option value="FEMALE">{t('register.genderFemale', 'Female')}</option>
                  <option value="OTHER">{t('register.genderOther', 'Other')}</option>
                </select>
              </div>

              <div>
                <label htmlFor="register-blood-group" className="block text-xs font-semibold text-slate-700 mb-1">
                  {t('register.bloodGroup', 'Blood Group')}
                </label>
                <select
                  id="register-blood-group"
                  name="bloodGroup"
                  value={bloodGroup}
                  onChange={(e) => setBloodGroup(e.target.value)}
                  className="w-full px-3 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-500/15 transition"
                >
                  <option value="A+">A+ Positive</option>
                  <option value="A-">A- Negative</option>
                  <option value="B+">B+ Positive</option>
                  <option value="B-">B- Negative</option>
                  <option value="AB+">AB+ Positive</option>
                  <option value="AB-">AB- Negative</option>
                  <option value="O+">O+ Positive</option>
                  <option value="O-">O- Negative</option>
                </select>
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="register-password" className="block text-xs font-semibold text-slate-700 mb-1">
                  {t('register.password', 'Password')}
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                  <input
                    type="password"
                    id="register-password"
                    name="new-password"
                    autoComplete="new-password"
                    required
                    value={password}
                    onChange={(e) => setPassword(e.target.value)}
                    placeholder={t('register.passwordPlaceholder', 'Min 8 characters')}
                    className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-500/15 transition"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="register-confirm-password" className="block text-xs font-semibold text-slate-700 mb-1">
                  {t('register.confirmPassword', 'Confirm Password')}
                </label>
                <div className="relative">
                  <Lock className="w-4 h-4 text-slate-400 absolute left-3 top-3" />
                  <input
                    type="password"
                    id="register-confirm-password"
                    name="confirm-password"
                    autoComplete="new-password"
                    required
                    value={confirmPassword}
                    onChange={(e) => setConfirmPassword(e.target.value)}
                    placeholder={t('register.confirmPasswordPlaceholder', 'Repeat password')}
                    className="w-full pl-10 pr-4 py-2.5 rounded-xl bg-white border border-slate-300 text-sm text-slate-900 placeholder-slate-400 focus:outline-none focus:border-teal-600 focus:ring-2 focus:ring-teal-500/15 transition"
                  />
                </div>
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
                  <span>{t('register.submitting', 'Creating Patient Profile...')}</span>
                </>
              ) : (
                <span>{t('register.submit', 'Register Patient Account')}</span>
              )}
            </button>
          </form>

          <div className="mt-8 pt-6 border-t border-slate-200 text-center text-xs text-slate-500">
            <span>{t('register.alreadyHaveAccount', 'Already have a patient account?')} </span>
            <Link to="/patient/login" className="text-teal-600 font-semibold hover:underline">
              {t('register.signIn', 'Sign In')}
            </Link>
          </div>
        </div>
      </div>
    </div>
  );
};
