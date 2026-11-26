import React, { useEffect, useState } from 'react';
import {
  Calendar,
  Building2,
  Mail,
  Phone,
  MapPin,
  RefreshCw,
  CheckCircle2,
  Clock,
  Loader2,
  AlertCircle,
  MessageSquare,
} from 'lucide-react';
import { platformService } from '../../services/platformService';

interface DemoRequestItem {
  id: string;
  full_name: string;
  work_email: string;
  phone: string;
  hospital_name: string;
  hospital_type: string;
  bed_capacity: string;
  city: string;
  preferred_date: string | null;
  message: string;
  status: string;
  admin_notes: string;
  handled_by_email: string;
  handled_at: string | null;
  created_at: string;
}

const STATUS_OPTIONS = ['NEW', 'CONTACTED', 'DEMO_SCHEDULED', 'CONVERTED', 'CLOSED'];

const STATUS_BADGE: Record<string, string> = {
  NEW: 'bg-cyan-50 text-cyan-800 border-cyan-200',
  CONTACTED: 'bg-amber-50 text-amber-800 border-amber-200',
  DEMO_SCHEDULED: 'bg-indigo-50 text-indigo-800 border-indigo-200',
  CONVERTED: 'bg-emerald-50 text-emerald-800 border-emerald-200',
  CLOSED: 'bg-slate-100 text-slate-600 border-slate-200',
};

export const DemoRequestsInboxPage: React.FC = () => {
  const [requests, setRequests] = useState<DemoRequestItem[]>([]);
  const [statusFilter, setStatusFilter] = useState<string>('ALL');
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [savingId, setSavingId] = useState<string | null>(null);
  const [notesDraft, setNotesDraft] = useState<Record<string, string>>({});

  const loadRequests = async (filter = statusFilter) => {
    setLoading(true);
    setError(null);
    try {
      const data = await platformService.getDemoRequests(filter);
      const list: DemoRequestItem[] = Array.isArray(data) ? data : [];
      setRequests(list);
      const drafts: Record<string, string> = {};
      list.forEach((item) => {
        drafts[item.id] = item.admin_notes || '';
      });
      setNotesDraft(drafts);
    } catch (err: any) {
      setError(err?.response?.data?.error || 'Unable to load incoming demo requests.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadRequests(statusFilter);
  }, [statusFilter]);

  const handleUpdate = async (id: string, statusVal: string) => {
    setSavingId(id);
    try {
      await platformService.updateDemoRequest(id, {
        status: statusVal,
        admin_notes: notesDraft[id] ?? '',
      });
      await loadRequests(statusFilter);
    } catch (err: any) {
      setError(err?.response?.data?.error || 'Failed to update demo request.');
    } finally {
      setSavingId(null);
    }
  };

  const newCount = requests.filter((r) => r.status === 'NEW').length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-extrabold text-slate-900 tracking-tight">
            Merugu Demo Requests Inbox
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Inbound hospital demo inquiries submitted from the Merugu SaaS website.
          </p>
        </div>

        <button
          type="button"
          onClick={() => loadRequests(statusFilter)}
          className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-xl bg-white border border-slate-200 hover:bg-slate-50 text-xs font-semibold text-slate-700 shadow-xs transition self-start"
        >
          <RefreshCw className="w-3.5 h-3.5" />
          <span>Refresh</span>
        </button>
      </div>

      {/* Filter Pills */}
      <div className="flex flex-wrap items-center gap-2">
        {['ALL', ...STATUS_OPTIONS].map((st) => (
          <button
            key={st}
            type="button"
            onClick={() => setStatusFilter(st)}
            className={`px-3 py-1.5 rounded-lg text-xs font-semibold border transition ${
              statusFilter === st
                ? 'bg-cyan-600 text-white border-cyan-600 shadow-xs'
                : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
            }`}
          >
            {st.replace(/_/g, ' ')}
            {st === 'NEW' && newCount > 0 ? ` (${newCount})` : ''}
          </button>
        ))}
      </div>

      {error && (
        <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {loading ? (
        <div className="flex items-center justify-center py-16 text-slate-500 gap-2 text-sm">
          <Loader2 className="w-5 h-5 animate-spin text-cyan-600" />
          <span>Loading demo requests...</span>
        </div>
      ) : requests.length === 0 ? (
        <div className="text-center py-16 bg-white rounded-2xl border border-dashed border-slate-300">
          <Calendar className="w-10 h-10 text-slate-300 mx-auto mb-3" />
          <h3 className="text-sm font-bold text-slate-800">No demo requests in this view</h3>
          <p className="text-xs text-slate-500 mt-1">
            When a hospital submits the Request a Demo form on Merugu, it will appear here immediately.
          </p>
        </div>
      ) : (
        <div className="space-y-4">
          {requests.map((req) => (
            <div
              key={req.id}
              className="p-5 rounded-2xl bg-white border border-slate-200 shadow-xs space-y-4"
            >
              <div className="flex flex-col md:flex-row md:items-start justify-between gap-4">
                <div className="space-y-1.5">
                  <div className="flex flex-wrap items-center gap-2">
                    <h3 className="text-base font-bold text-slate-900 flex items-center gap-2">
                      <Building2 className="w-4 h-4 text-cyan-600" />
                      <span>{req.hospital_name}</span>
                    </h3>
                    <span
                      className={`px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                        STATUS_BADGE[req.status] || STATUS_BADGE.NEW
                      }`}
                    >
                      {req.status.replace(/_/g, ' ')}
                    </span>
                    {req.bed_capacity && (
                      <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-600 text-[10px] font-semibold">
                        {req.bed_capacity}
                      </span>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-600">
                    <span className="font-semibold text-slate-800">{req.full_name}</span>
                    <span className="inline-flex items-center gap-1">
                      <Mail className="w-3.5 h-3.5 text-slate-400" />
                      {req.work_email}
                    </span>
                    <span className="inline-flex items-center gap-1">
                      <Phone className="w-3.5 h-3.5 text-slate-400" />
                      {req.phone}
                    </span>
                    {req.city && (
                      <span className="inline-flex items-center gap-1">
                        <MapPin className="w-3.5 h-3.5 text-slate-400" />
                        {req.city}
                      </span>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-500">
                    <span className="inline-flex items-center gap-1">
                      <Clock className="w-3 h-3" />
                      Submitted: {new Date(req.created_at).toLocaleString()}
                    </span>
                    {req.preferred_date && (
                      <span className="inline-flex items-center gap-1 text-cyan-700 font-semibold">
                        <Calendar className="w-3 h-3" />
                        Preferred Date: {req.preferred_date}
                      </span>
                    )}
                  </div>
                </div>

                {/* Status Selector */}
                <div className="flex items-center gap-2 shrink-0">
                  <select
                    value={req.status}
                    disabled={savingId === req.id}
                    onChange={(e) => handleUpdate(req.id, e.target.value)}
                    className="px-3 py-1.5 rounded-lg border border-slate-300 text-xs font-semibold bg-white focus:outline-none focus:border-cyan-600"
                  >
                    {STATUS_OPTIONS.map((opt) => (
                      <option key={opt} value={opt}>
                        {opt.replace(/_/g, ' ')}
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              {req.message && (
                <div className="p-3 rounded-xl bg-slate-50 border border-slate-100 text-xs text-slate-700 flex items-start gap-2">
                  <MessageSquare className="w-3.5 h-3.5 text-slate-400 shrink-0 mt-0.5" />
                  <span>{req.message}</span>
                </div>
              )}

              {/* Admin Notes */}
              <div className="flex flex-col sm:flex-row items-stretch sm:items-center gap-2 pt-2 border-t border-slate-100">
                <input
                  type="text"
                  value={notesDraft[req.id] ?? ''}
                  onChange={(e) =>
                    setNotesDraft((prev) => ({ ...prev, [req.id]: e.target.value }))
                  }
                  placeholder="Add internal follow-up notes (e.g., Zoom link sent, demo booked for Friday)..."
                  className="flex-1 px-3 py-1.5 rounded-lg border border-slate-200 text-xs focus:outline-none focus:border-cyan-600"
                />
                <button
                  type="button"
                  disabled={savingId === req.id}
                  onClick={() => handleUpdate(req.id, req.status)}
                  className="inline-flex items-center justify-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold transition disabled:opacity-50"
                >
                  {savingId === req.id ? (
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                  ) : (
                    <CheckCircle2 className="w-3.5 h-3.5" />
                  )}
                  <span>Save Notes</span>
                </button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
};
