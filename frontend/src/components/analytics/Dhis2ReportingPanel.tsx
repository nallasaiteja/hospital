import React, { useEffect, useState } from 'react';
import {
  Globe2,
  Download,
  FileJson,
  FileSpreadsheet,
  RefreshCw,
  CheckCircle2,
  AlertCircle,
  Loader2,
  Send,
  ShieldCheck,
} from 'lucide-react';
import { abdmService } from '../../services/abdmService';

export const Dhis2ReportingPanel: React.FC = () => {
  const today = new Date().toISOString().split('T')[0];
  const monthStart = `${today.slice(0, 7)}-01`;

  const [fromDate, setFromDate] = useState(monthStart);
  const [toDate, setToDate] = useState(today);
  const [data, setData] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [successMsg, setSuccessMsg] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);

  const loadAggregate = async (f = fromDate, t = toDate) => {
    setLoading(true);
    setError(null);
    try {
      const res = await abdmService.getDhis2Aggregate({ from_date: f, to_date: t });
      setData(res);
    } catch (err: any) {
      setError(err?.response?.data?.error || 'Unable to compute DHIS2 public health aggregates.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAggregate();
  }, []);

  const handleDownloadJson = async () => {
    if (!data?.dhis2_payload) return;
    setExporting(true);
    setSuccessMsg(null);
    try {
      const blob = new Blob([JSON.stringify(data.dhis2_payload, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `dhis2_dataValueSet_${data.hospital_code}_${data.period}.json`;
      a.click();
      URL.revokeObjectURL(url);

      await abdmService.recordDhis2Submission({
        period: data.period,
        org_unit_id: data.org_unit_id,
        submission_mode: 'EXPORT_JSON',
        payload_json: data.dhis2_payload,
      });
      setSuccessMsg('Official DHIS2 dataValueSets JSON downloaded and logged.');
      await loadAggregate();
    } catch {
      setError('Export downloaded, but submission audit log could not be saved.');
    } finally {
      setExporting(false);
    }
  };

  const handleDownloadCsv = async () => {
    if (!data?.indicators) return;
    setExporting(true);
    setSuccessMsg(null);
    try {
      const rows = [
        ['dataElement', 'indicatorName', 'category', 'period', 'orgUnit', 'value'],
        ...data.indicators.map((ind: any) => [
          ind.dataElement,
          `"${ind.name}"`,
          ind.category,
          data.period,
          data.org_unit_id,
          ind.value,
        ]),
      ];
      const csv = rows.map((r) => r.join(',')).join('\n');
      const blob = new Blob([csv], { type: 'text/csv;charset=utf-8;' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = `dhis2_public_health_${data.hospital_code}_${data.period}.csv`;
      a.click();
      URL.revokeObjectURL(url);

      await abdmService.recordDhis2Submission({
        period: data.period,
        org_unit_id: data.org_unit_id,
        submission_mode: 'EXPORT_CSV',
        payload_json: data.dhis2_payload,
      });
      setSuccessMsg('DHIS2 CSV report downloaded and logged.');
      await loadAggregate();
    } catch {
      setError('CSV exported, but submission audit log could not be saved.');
    } finally {
      setExporting(false);
    }
  };

  const handleRecordApiSubmission = async () => {
    if (!data?.dhis2_payload) return;
    setExporting(true);
    setSuccessMsg(null);
    try {
      await abdmService.recordDhis2Submission({
        period: data.period,
        org_unit_id: data.org_unit_id,
        submission_mode: 'API_PUSH',
        payload_json: data.dhis2_payload,
      });
      setSuccessMsg(`DHIS2 aggregate dataset for period ${data.period} marked as submitted for ${data.org_unit_id}.`);
      await loadAggregate();
    } catch (err: any) {
      setError(err?.response?.data?.error || 'Unable to record DHIS2 submission.');
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="space-y-6">
      {/* Banner */}
      <div className="p-5 rounded-2xl bg-gradient-to-r from-indigo-50 via-white to-cyan-50 border border-indigo-200 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div>
          <div className="inline-flex items-center gap-1.5 px-2.5 py-0.5 rounded-full bg-indigo-100 text-indigo-900 text-[10px] font-bold uppercase tracking-wider">
            <Globe2 className="w-3.5 h-3.5" /> DHIS2 &bull; District Health Information Software
          </div>
          <h2 className="text-lg font-extrabold text-slate-900 mt-1.5">
            Anonymized Public Health &amp; Disease Surveillance Reporting
          </h2>
          <p className="text-xs text-slate-600 mt-0.5">
            Auto-aggregates hospital OPD, IPD, Emergency, and Diagnostic volumes into standard DHIS2 <code>dataValueSets</code> format with zero patient PII.
          </p>
        </div>

        {/* Date Range Filter */}
        <div className="flex flex-wrap items-center gap-2">
          <input
            type="date"
            value={fromDate}
            onChange={(e) => setFromDate(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
          />
          <span className="text-xs text-slate-400">to</span>
          <input
            type="date"
            value={toDate}
            onChange={(e) => setToDate(e.target.value)}
            className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white"
          />
          <button
            type="button"
            onClick={() => loadAggregate(fromDate, toDate)}
            className="px-3.5 py-1.5 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
          >
            <RefreshCw className="w-3.5 h-3.5" /> Apply
          </button>
        </div>
      </div>

      {error && (
        <div className="p-3.5 rounded-xl bg-rose-50 border border-rose-200 text-rose-800 text-xs flex items-center gap-2">
          <AlertCircle className="w-4 h-4 shrink-0" /> <span>{error}</span>
        </div>
      )}
      {successMsg && (
        <div className="p-3.5 rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4 shrink-0" /> <span>{successMsg}</span>
        </div>
      )}

      {loading ? (
        <div className="p-10 text-center text-xs text-slate-500 flex items-center justify-center gap-2">
          <Loader2 className="w-4 h-4 animate-spin text-indigo-600" /> Computing anonymized DHIS2 indicators...
        </div>
      ) : data && (
        <>
          {/* Export Action Bar */}
          <div className="flex flex-wrap items-center justify-between gap-3 p-4 rounded-2xl bg-white border border-slate-200 shadow-xs">
            <div className="text-xs text-slate-600 flex flex-wrap items-center gap-3">
              <span className="inline-flex items-center gap-1 font-semibold text-slate-900">
                <ShieldCheck className="w-4 h-4 text-emerald-600" /> Zero-PII Aggregate Dataset
              </span>
              <span>OrgUnit: <strong className="font-mono text-indigo-700">{data.org_unit_id}</strong></span>
              <span>Period: <strong className="font-mono">{data.period}</strong></span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                disabled={exporting}
                onClick={handleDownloadJson}
                className="px-3.5 py-2 rounded-xl bg-slate-900 hover:bg-slate-800 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                <FileJson className="w-3.5 h-3.5" /> Export DHIS2 JSON
              </button>
              <button
                type="button"
                disabled={exporting}
                onClick={handleDownloadCsv}
                className="px-3.5 py-2 rounded-xl bg-white hover:bg-slate-50 border border-slate-300 text-slate-800 text-xs font-semibold inline-flex items-center gap-1.5"
              >
                <FileSpreadsheet className="w-3.5 h-3.5" /> Export CSV
              </button>
              <button
                type="button"
                disabled={exporting}
                onClick={handleRecordApiSubmission}
                className="px-3.5 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-700 text-white text-xs font-semibold inline-flex items-center gap-1.5"
              >
                <Send className="w-3.5 h-3.5" /> Submit to DHIS2 Gateway
              </button>
            </div>
          </div>

          {/* Indicators Table + JSON Preview */}
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-6">
            <div className="lg:col-span-7 bg-white rounded-2xl border border-slate-200 overflow-hidden shadow-xs">
              <table className="w-full text-xs text-left">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase text-[10px]">
                  <tr>
                    <th className="p-3">Data Element</th>
                    <th className="p-3">Public Health Indicator</th>
                    <th className="p-3">Category</th>
                    <th className="p-3 text-right">Count</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {(data.indicators || []).map((ind: any) => (
                    <tr key={ind.dataElement} className="hover:bg-slate-50/70">
                      <td className="p-3 font-mono text-[11px] text-indigo-700 font-semibold">{ind.dataElement}</td>
                      <td className="p-3 font-medium text-slate-900">{ind.name}</td>
                      <td className="p-3 text-slate-500">{ind.category}</td>
                      <td className="p-3 text-right font-extrabold text-slate-900">{ind.value}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="lg:col-span-5 bg-slate-900 text-cyan-200 rounded-2xl p-4 border border-slate-800 overflow-auto max-h-96">
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-bold uppercase tracking-wider text-slate-400">
                  DHIS2 Web API Payload (/api/dataValueSets)
                </span>
                <Download className="w-3.5 h-3.5 text-cyan-400" />
              </div>
              <pre className="text-[11px] font-mono leading-relaxed whitespace-pre-wrap">
                {JSON.stringify(data.dhis2_payload, null, 2)}
              </pre>
            </div>
          </div>

          {/* Recent Submissions */}
          {data.recent_submissions?.length > 0 && (
            <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-xs">
              <h3 className="text-xs font-bold uppercase tracking-wider text-slate-600 mb-3">
                Recent DHIS2 Exports &amp; Submissions
              </h3>
              <div className="divide-y divide-slate-100 text-xs">
                {data.recent_submissions.map((sub: any) => (
                  <div key={sub.id} className="py-2 flex flex-wrap items-center justify-between gap-2">
                    <div className="flex items-center gap-3">
                      <span className="font-mono font-bold text-indigo-700">{sub.period}</span>
                      <span className="text-slate-600">{sub.org_unit_id}</span>
                      <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 text-[10px] font-semibold">
                        {sub.submission_mode}
                      </span>
                    </div>
                    <div className="text-[11px] text-slate-500">
                      {sub.submitted_by_email} &bull; {new Date(sub.created_at).toLocaleString()}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
};
