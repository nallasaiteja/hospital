import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Building2, ChevronRight, ShieldCheck, LogOut } from 'lucide-react';
import { useAuth } from '../../context/AuthContext';

export const HospitalSelectPage: React.FC = () => {
  const { userProfile, memberships, switchHospital, logout } = useAuth();
  const navigate = useNavigate();
  const [selectingId, setSelectingId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const handleSelect = async (hospitalId: string) => {
    setSelectingId(hospitalId);
    setError(null);
    const ok = await switchHospital(hospitalId);
    if (ok) {
      navigate('/staff/dashboard', { replace: true });
    } else {
      setError('Unable to enter this hospital workspace. The hospital may be suspended or your membership inactive.');
      setSelectingId(null);
    }
  };

  return (
    <div className="min-h-screen bg-slate-50 flex items-center justify-center p-4">
      <div className="max-w-2xl w-full bg-white rounded-2xl border border-slate-200 shadow-sm p-6 sm:p-8 space-y-6">
        <div className="flex items-start justify-between gap-4 border-b border-slate-200 pb-4">
          <div>
            <span className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-cyan-50 text-cyan-800 border border-cyan-200 text-xs font-semibold mb-1.5">
              <ShieldCheck className="w-3.5 h-3.5" /> Verified Multi-Hospital Identity
            </span>
            <h1 className="text-xl sm:text-2xl font-bold text-slate-900">Select Hospital Workspace</h1>
            <p className="text-xs sm:text-sm text-slate-500 mt-1">
              Signed in as <strong>{userProfile?.email}</strong>. Choose which hospital tenant you want to access right now.
            </p>
          </div>
          <button
            onClick={async () => { await logout(); navigate('/staff/login'); }}
            className="px-3 py-1.5 rounded-xl border border-slate-200 text-xs font-semibold text-slate-600 hover:bg-slate-50 flex items-center gap-1.5"
          >
            <LogOut className="w-3.5 h-3.5" /> Sign Out
          </button>
        </div>

        {error && (
          <div className="p-3 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs font-medium">
            {error}
          </div>
        )}

        <div className="grid grid-cols-1 gap-3">
          {memberships.map((m) => (
            <button
              key={m.id}
              disabled={selectingId !== null || m.hospital_status !== 'ACTIVE'}
              onClick={() => handleSelect(m.hospital_id)}
              className="w-full p-4 rounded-xl border border-slate-200 hover:border-cyan-500 hover:bg-cyan-50/30 transition text-left flex items-center justify-between gap-4 disabled:opacity-50"
            >
              <div className="flex items-center gap-3.5">
                <div className="w-11 h-11 rounded-xl bg-cyan-50 text-cyan-700 border border-cyan-200 flex items-center justify-center shrink-0">
                  <Building2 className="w-5 h-5" />
                </div>
                <div>
                  <div className="font-bold text-sm text-slate-900 flex items-center gap-2">
                    {m.hospital_name}
                    <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-slate-100 text-slate-600">{m.hospital_code}</span>
                  </div>
                  <div className="text-xs text-slate-600 mt-0.5">
                    Role: <strong className="text-cyan-800">{m.role_display}</strong>
                    {m.branch_name ? ` • Branch: ${m.branch_name}` : ''}
                  </div>
                </div>
              </div>
              <div className="flex items-center gap-2">
                <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                  m.hospital_status === 'ACTIVE' ? 'bg-emerald-50 text-emerald-700 border border-emerald-200' : 'bg-rose-50 text-rose-700 border border-rose-200'
                }`}>
                  {m.hospital_status}
                </span>
                <ChevronRight className="w-4 h-4 text-slate-400" />
              </div>
            </button>
          ))}
        </div>
      </div>
    </div>
  );
};
