import React, { useEffect, useState } from 'react';
import { Building2, CheckCircle2, Save, Settings } from 'lucide-react';
import { platformService } from '../../services/platformService';

export const HospitalSettingsOnboardingPage: React.FC = () => {
  const [data, setData] = useState<any>(null);
  const [saving, setSaving] = useState(false);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [form, setForm] = useState<any>({
    name: '',
    tax_identifier: '',
    contact_email: '',
    contact_phone: '',
    currency: 'INR',
    timezone: 'Asia/Kolkata',
    working_hours: '08:00 - 20:00',
    gst_rate_pct: '0',
    appointment_slot_mins: '15',
  });

  useEffect(() => {
    platformService.getTenantSettings().then((res) => {
      setData(res);
      const h = res.hospital || {};
      const s = h.settings_json || {};
      setForm({
        name: h.name || '',
        tax_identifier: h.tax_identifier || '',
        contact_email: h.contact_email || '',
        contact_phone: h.contact_phone || '',
        currency: h.currency || 'INR',
        timezone: h.timezone || 'Asia/Kolkata',
        working_hours: s.working_hours || '08:00 - 20:00',
        gst_rate_pct: String(s.gst_rate_pct ?? '0'),
        appointment_slot_mins: String(s.appointment_slot_mins ?? '15'),
      });
    });
  }, []);

  const handleSave = async (completeOnboarding = false) => {
    setSaving(true);
    setSavedMsg(null);
    try {
      await platformService.updateTenantSettings({
        name: form.name,
        tax_identifier: form.tax_identifier,
        contact_email: form.contact_email,
        contact_phone: form.contact_phone,
        currency: form.currency,
        timezone: form.timezone,
        onboarding_completed: completeOnboarding ? true : data?.hospital?.onboarding_completed,
        settings_json: {
          working_hours: form.working_hours,
          gst_rate_pct: Number(form.gst_rate_pct),
          appointment_slot_mins: Number(form.appointment_slot_mins),
        },
      });
      setSavedMsg(completeOnboarding ? 'Hospital onboarding completed & settings saved!' : 'Hospital settings updated successfully.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="p-6 max-w-4xl mx-auto space-y-6">
      <div className="flex items-center justify-between border-b border-slate-200 pb-4">
        <div>
          <h1 className="text-2xl font-bold text-slate-900 flex items-center gap-2.5">
            <Settings className="w-6 h-6 text-cyan-600" />
            Hospital Settings &amp; Tenant Onboarding
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Configure your hospital&apos;s branding, tax rules, appointment slots, and operational preferences independently.
          </p>
        </div>
        {data?.subscription && (
          <span className="px-3 py-1 rounded-full bg-cyan-50 text-cyan-800 border border-cyan-200 text-xs font-bold">
            Plan: {data.subscription.plan_name} ({data.subscription.status})
          </span>
        )}
      </div>

      {savedMsg && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs font-semibold flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4" /> {savedMsg}
        </div>
      )}

      <div className="bg-white rounded-2xl border border-slate-200 p-6 shadow-xs space-y-4">
        <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Hospital Display Name</label>
            <input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Tax Identifier (GSTIN / PAN)</label>
            <input value={form.tax_identifier} onChange={(e) => setForm({ ...form, tax_identifier: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Working Hours</label>
            <input value={form.working_hours} onChange={(e) => setForm({ ...form, working_hours: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm" />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-700 mb-1">Default OPD Slot Duration (mins)</label>
            <input type="number" value={form.appointment_slot_mins} onChange={(e) => setForm({ ...form, appointment_slot_mins: e.target.value })}
              className="w-full px-3 py-2 rounded-xl border border-slate-300 text-sm" />
          </div>
        </div>

        <div className="pt-3 flex items-center justify-end gap-3">
          <button onClick={() => handleSave(false)} disabled={saving}
            className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50 flex items-center gap-1.5">
            <Save className="w-3.5 h-3.5" /> Save Settings
          </button>
          <button onClick={() => handleSave(true)} disabled={saving}
            className="px-4 py-2 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-xs font-semibold flex items-center gap-1.5">
            <Building2 className="w-3.5 h-3.5" /> Save &amp; Complete Onboarding
          </button>
        </div>
      </div>
    </div>
  );
};
