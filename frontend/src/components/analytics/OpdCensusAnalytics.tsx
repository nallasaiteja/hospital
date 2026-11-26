import React, { useState, useEffect, useMemo } from 'react';
import {
  Users,
  CheckCircle2,
  DollarSign,
  Receipt,
  AlertCircle,
  Calendar,
  RotateCcw,
  Download,
  Search,
  Building,
  Stethoscope,
  Filter,
  RefreshCw,
  Clock,
  TrendingUp,
} from 'lucide-react';
import { reportsDashboardService } from '../../services/api';
import { useBranch } from '../../context/BranchContext';
import { useAuth } from '../../context/AuthContext';
import { AlertBanner } from '../common/AlertBanner';

export interface DoctorBreakdownItem {
  doctor_id: string;
  doctor_name: string;
  department_name: string;
  total_consultations: number;
  completed_consultations: number;
  walk_in_consultations: number;
  scheduled_consultations: number;
  billed_revenue: number;
  collected_revenue: number;
  outstanding_balance: number;
  invoice_count: number;
}

export interface OpdCensusAnalyticsData {
  as_of_date: string;
  date_range: {
    from_date: string;
    to_date: string;
  };
  branch_id?: string;
  summary: {
    total_consultations: number;
    completed_consultations: number;
    walk_in_consultations: number;
    scheduled_consultations: number;
    completion_rate_pct: number;
    billed_revenue: number;
    collected_revenue: number;
    outstanding_balance: number;
    generated_invoice_count: number;
  };
  doctor_breakdown: DoctorBreakdownItem[];
}

interface OpdCensusAnalyticsProps {
  branchId?: string;
  showBranchSelector?: boolean;
  showHeader?: boolean;
}

export const OpdCensusAnalytics: React.FC<OpdCensusAnalyticsProps> = ({
  branchId: propBranchId,
  showBranchSelector = false,
  showHeader = true,
}) => {
  const { currentBranch, branches } = useBranch();
  const { role } = useAuth();

  const isSuperAdmin = role === 'SUPER_ADMIN';
  const effectiveBranchId = propBranchId !== undefined ? propBranchId : currentBranch?.id || '';

  // Filter State
  const [selectedBranchId, setSelectedBranchId] = useState<string>(effectiveBranchId);
  const [fromDate, setFromDate] = useState<string>(() => {
    return new Date().toISOString().split('T')[0];
  });
  const [toDate, setToDate] = useState<string>(() => {
    return new Date().toISOString().split('T')[0];
  });
  const [datePreset, setDatePreset] = useState<'TODAY' | 'MONTH' | 'ALL'>('TODAY');

  // Search & Sorting in Table
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [sortField, setSortField] = useState<'total' | 'completed' | 'walk_in' | 'billed' | 'collected'>('total');
  const [sortAsc, setSortAsc] = useState<boolean>(false);

  // Data & Request State
  const [loading, setLoading] = useState<boolean>(true);
  const [refreshing, setRefreshing] = useState<boolean>(false);
  const [error, setError] = useState<string | null>(null);
  const [data, setData] = useState<OpdCensusAnalyticsData | null>(null);

  // Sync propBranchId when updated by parent
  useEffect(() => {
    if (propBranchId !== undefined) {
      setSelectedBranchId(propBranchId);
    }
  }, [propBranchId]);

  // Handle Date Presets
  const handleDatePresetChange = (preset: 'TODAY' | 'MONTH' | 'ALL') => {
    setDatePreset(preset);
    const todayStr = new Date().toISOString().split('T')[0];
    if (preset === 'TODAY') {
      setFromDate(todayStr);
      setToDate(todayStr);
    } else if (preset === 'MONTH') {
      const now = new Date();
      const firstDay = new Date(now.getFullYear(), now.getMonth(), 1).toISOString().split('T')[0];
      setFromDate(firstDay);
      setToDate(todayStr);
    } else if (preset === 'ALL') {
      setFromDate('');
      setToDate('');
    }
  };

  // Reset Filters
  const handleResetFilters = () => {
    handleDatePresetChange('TODAY');
    setSearchQuery('');
    if (!showBranchSelector && effectiveBranchId) {
      setSelectedBranchId(effectiveBranchId);
    }
  };

  // Fetch Analytics from Backend
  const fetchAnalytics = async (isManualRefresh = false) => {
    try {
      if (isManualRefresh) {
        setRefreshing(true);
      } else {
        setLoading(true);
      }
      setError(null);

      const params: { branch_id?: string; from_date?: string; to_date?: string } = {};
      if (selectedBranchId) params.branch_id = selectedBranchId;
      if (fromDate) params.from_date = fromDate;
      if (toDate) params.to_date = toDate;

      const res = await reportsDashboardService.getOpdCensusAnalytics(params);
      setData(res);
    } catch (err: any) {
      console.error('Failed to load OPD Census & Analytics:', err);
      const msg =
        err.response?.data?.error ||
        err.response?.data?.detail ||
        'Unable to retrieve OPD Census & Revenue Analytics. Please check your connection.';
      setError(msg);
    } finally {
      setLoading(false);
      setRefreshing(false);
    }
  };

  // Trigger fetch on parameter changes
  useEffect(() => {
    fetchAnalytics();
  }, [selectedBranchId, fromDate, toDate]);

  // Filtered & Sorted Doctors
  const filteredDoctors = useMemo(() => {
    if (!data?.doctor_breakdown) return [];

    let list = [...data.doctor_breakdown];

    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      list = list.filter(
        d =>
          d.doctor_name.toLowerCase().includes(q) ||
          d.department_name.toLowerCase().includes(q)
      );
    }

    list.sort((a, b) => {
      let valA = 0;
      let valB = 0;
      if (sortField === 'total') {
        valA = a.total_consultations;
        valB = b.total_consultations;
      } else if (sortField === 'completed') {
        valA = a.completed_consultations;
        valB = b.completed_consultations;
      } else if (sortField === 'walk_in') {
        valA = a.walk_in_consultations;
        valB = b.walk_in_consultations;
      } else if (sortField === 'billed') {
        valA = a.billed_revenue;
        valB = b.billed_revenue;
      } else if (sortField === 'collected') {
        valA = a.collected_revenue;
        valB = b.collected_revenue;
      }
      return sortAsc ? valA - valB : valB - valA;
    });

    return list;
  }, [data?.doctor_breakdown, searchQuery, sortField, sortAsc]);

  // Export to CSV
  const handleExportCsv = () => {
    if (!data) return;

    const headers = [
      'Doctor Name',
      'Department',
      'Total Consultations',
      'Completed',
      'Walk-ins',
      'Scheduled',
      'Billed Revenue (₹)',
      'Collected Revenue (₹)',
      'Outstanding Balance (₹)',
      'Invoice Count',
    ];

    const rows = filteredDoctors.map(d => [
      `"${d.doctor_name}"`,
      `"${d.department_name}"`,
      d.total_consultations,
      d.completed_consultations,
      d.walk_in_consultations,
      d.scheduled_consultations,
      d.billed_revenue.toFixed(2),
      d.collected_revenue.toFixed(2),
      d.outstanding_balance.toFixed(2),
      d.invoice_count,
    ]);

    // Summary totals row
    rows.push([
      '"TOTAL"',
      '""',
      data.summary.total_consultations,
      data.summary.completed_consultations,
      data.summary.walk_in_consultations,
      data.summary.scheduled_consultations,
      data.summary.billed_revenue.toFixed(2),
      data.summary.collected_revenue.toFixed(2),
      data.summary.outstanding_balance.toFixed(2),
      data.summary.generated_invoice_count,
    ]);

    const csvContent =
      'data:text/csv;charset=utf-8,' +
      [headers.join(','), ...rows.map(e => e.join(','))].join('\n');

    const encodedUri = encodeURI(csvContent);
    const link = document.createElement('a');
    link.setAttribute('href', encodedUri);
    const dateLabel = fromDate ? `${fromDate}_to_${toDate || 'today'}` : 'all_time';
    link.setAttribute('download', `OPD_Performance_Revenue_${dateLabel}.csv`);
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
  };

  const formatInr = (amount: number) => {
    return '₹' + amount.toLocaleString('en-IN', {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  };

  return (
    <div className="space-y-6">
      {/* 1. Header & Description */}
      {showHeader && (
        <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 pb-4 border-b border-slate-200">
          <div>
            <div className="flex items-center gap-2 mb-1">
              <span className="px-2.5 py-0.5 rounded-full text-[11px] font-bold bg-cyan-50 text-cyan-800 border border-cyan-200">
                Audited Clinical & Financial Revenue
              </span>
              <span className="text-xs text-slate-400 font-medium">&bull; Single Source of Truth</span>
            </div>
            <h2 className="text-xl sm:text-2xl font-bold text-slate-900 tracking-tight flex items-center gap-2.5">
              <Stethoscope className="w-6 h-6 text-cyan-600" />
              OPD Performance & Consultation Revenue Report
            </h2>
            <p className="text-xs sm:text-sm text-slate-500 mt-1">
              Audited clinical volume, completion rates, and doctor-wise consultation billing receipts.
            </p>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              onClick={() => fetchAnalytics(true)}
              disabled={refreshing}
              className="px-3 py-1.5 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50 flex items-center gap-1.5 transition disabled:opacity-50"
              title="Refresh Analytics"
            >
              <RefreshCw className={`w-3.5 h-3.5 ${refreshing ? 'animate-spin text-cyan-600' : 'text-slate-500'}`} />
              <span>Refresh</span>
            </button>
            <button
              onClick={handleExportCsv}
              disabled={loading || !data || data.doctor_breakdown.length === 0}
              className="px-3 py-1.5 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-xs font-semibold shadow-xs flex items-center gap-1.5 transition disabled:opacity-50"
              title="Export Report to CSV"
            >
              <Download className="w-3.5 h-3.5" />
              <span>Export CSV</span>
            </button>
          </div>
        </div>
      )}

      {/* 2. Date & Branch Filters */}
      <div className="bg-white border border-slate-200 rounded-2xl p-4 sm:p-5 shadow-xs space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          {/* Quick Date Presets */}
          <div className="flex items-center gap-1.5 bg-slate-100/80 p-1 rounded-xl">
            {(['TODAY', 'MONTH', 'ALL'] as const).map(preset => (
              <button
                key={preset}
                onClick={() => handleDatePresetChange(preset)}
                className={`px-3 py-1 text-xs font-semibold rounded-lg transition-all ${
                  datePreset === preset
                    ? 'bg-white text-slate-900 shadow-xs'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {preset === 'TODAY' ? 'Today' : preset === 'MONTH' ? 'This Month' : 'All Dates'}
              </button>
            ))}
          </div>

          {/* Date Range Selectors */}
          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1.5 bg-slate-50 px-2.5 py-1.5 rounded-xl border border-slate-300 text-xs">
              <Calendar className="w-3.5 h-3.5 text-slate-500" />
              <span className="text-slate-500 font-medium">From:</span>
              <input
                type="date"
                value={fromDate}
                onChange={e => {
                  setFromDate(e.target.value);
                  setDatePreset('ALL');
                }}
                className="bg-transparent text-slate-800 outline-none text-xs [color-scheme:light]"
              />
            </div>
            <span className="text-slate-400">&rarr;</span>
            <div className="flex items-center gap-1.5 bg-slate-50 px-2.5 py-1.5 rounded-xl border border-slate-300 text-xs">
              <Calendar className="w-3.5 h-3.5 text-slate-500" />
              <span className="text-slate-500 font-medium">To:</span>
              <input
                type="date"
                value={toDate}
                onChange={e => {
                  setToDate(e.target.value);
                  setDatePreset('ALL');
                }}
                className="bg-transparent text-slate-800 outline-none text-xs [color-scheme:light]"
              />
            </div>

            <button
              onClick={() => fetchAnalytics(false)}
              className="px-3 py-1.5 rounded-xl bg-cyan-600 hover:bg-cyan-700 text-white text-xs font-semibold transition"
            >
              Apply Filter
            </button>
            <button
              onClick={handleResetFilters}
              className="px-2.5 py-1.5 rounded-xl border border-slate-300 hover:bg-slate-100 text-slate-600 text-xs font-semibold transition flex items-center gap-1"
              title="Reset to default filters"
            >
              <RotateCcw className="w-3 h-3" />
              <span>Reset</span>
            </button>
          </div>
        </div>

        {/* Branch Scope Display / Selector */}
        <div className="pt-3 border-t border-slate-100 flex flex-wrap items-center justify-between gap-3 text-xs">
          {showBranchSelector && isSuperAdmin ? (
            <div className="flex items-center gap-2">
              <Building className="w-3.5 h-3.5 text-slate-500" />
              <span className="text-slate-600 font-medium">Branch Scope:</span>
              <select
                value={selectedBranchId}
                onChange={e => setSelectedBranchId(e.target.value)}
                className="bg-white border border-slate-300 rounded-xl px-2.5 py-1 text-xs text-slate-800 outline-none focus:border-cyan-600"
              >
                <option value="">All Hospital Branches</option>
                {branches &&
                  branches.map(b => (
                    <option key={b.id} value={b.id}>
                      {b.name} ({b.code})
                    </option>
                  ))}
              </select>
            </div>
          ) : (
            <div className="flex items-center gap-2">
              <Building className="w-3.5 h-3.5 text-cyan-600" />
              <span className="text-slate-600 font-medium">Audited Facility:</span>
              <span className="font-bold text-slate-900 bg-slate-100 px-2 py-0.5 rounded-md border border-slate-200">
                {currentBranch?.name || 'Assigned Branch'}
              </span>
            </div>
          )}

          <div className="text-slate-400 text-[11px] font-medium flex items-center gap-1.5">
            <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse"></span>
            Real-time live audit &bull; PostgreSQL Reconciliation
          </div>
        </div>
      </div>

      {/* Error Banner */}
      {error && (
        <AlertBanner
          type="error"
          message={error}
          onRetry={() => fetchAnalytics(false)}
          onClose={() => setError(null)}
        />
      )}

      {/* Loading Skeleton */}
      {loading && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {[...Array(4)].map((_, i) => (
              <div key={i} className="h-32 bg-white border border-slate-200 rounded-2xl p-5 animate-pulse space-y-3">
                <div className="h-3.5 bg-slate-100 rounded w-1/2"></div>
                <div className="h-8 bg-slate-100 rounded w-3/4"></div>
                <div className="h-3 bg-slate-100 rounded w-1/3"></div>
              </div>
            ))}
          </div>
          <div className="h-64 bg-white border border-slate-200 rounded-2xl p-5 animate-pulse"></div>
        </div>
      )}

      {/* 3. Summary Analytics KPI Cards */}
      {!loading && data && (
        <div className="space-y-6">
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
            {/* Card 1: Total Consultations */}
            <div className="p-5 rounded-2xl bg-white border border-slate-200 shadow-xs hover:border-cyan-500 transition">
              <div className="flex items-center justify-between text-slate-500 mb-2">
                <span className="text-xs font-bold text-slate-600">Total Consultations</span>
                <div className="w-8 h-8 rounded-lg bg-cyan-50 text-cyan-700 flex items-center justify-center border border-cyan-100">
                  <Users className="w-4 h-4" />
                </div>
              </div>
              <div className="text-2xl sm:text-3xl font-extrabold text-slate-900 tracking-tight">
                {data.summary.total_consultations}
              </div>
              <div className="mt-2.5 pt-2 border-t border-slate-100 flex items-center justify-between text-[11px]">
                <span className="text-emerald-700 font-semibold flex items-center gap-1">
                  <TrendingUp className="w-3 h-3" />
                  {data.summary.completion_rate_pct}% completion rate
                </span>
                <span className="text-slate-400 font-medium">
                  {data.summary.completed_consultations} completed
                </span>
              </div>
            </div>

            {/* Card 2: Billed Consultation Fees */}
            <div className="p-5 rounded-2xl bg-white border border-slate-200 shadow-xs hover:border-blue-500 transition">
              <div className="flex items-center justify-between text-slate-500 mb-2">
                <span className="text-xs font-bold text-slate-600">Billed Consultation Fees</span>
                <div className="w-8 h-8 rounded-lg bg-blue-50 text-blue-700 flex items-center justify-center border border-blue-100">
                  <Receipt className="w-4 h-4" />
                </div>
              </div>
              <div className="text-2xl sm:text-3xl font-extrabold text-blue-900 tracking-tight">
                {formatInr(data.summary.billed_revenue)}
              </div>
              <div className="mt-2.5 pt-2 border-t border-slate-100 flex items-center justify-between text-[11px]">
                <span className="text-blue-700 font-semibold">
                  {data.summary.generated_invoice_count} invoices generated
                </span>
                <span className="text-slate-400 font-medium">Gross Billed</span>
              </div>
            </div>

            {/* Card 3: Collected Revenue */}
            <div className="p-5 rounded-2xl bg-white border border-slate-200 shadow-xs hover:border-emerald-500 transition">
              <div className="flex items-center justify-between text-slate-500 mb-2">
                <span className="text-xs font-bold text-slate-600">Collected Revenue</span>
                <div className="w-8 h-8 rounded-lg bg-emerald-50 text-emerald-700 flex items-center justify-center border border-emerald-100">
                  <CheckCircle2 className="w-4 h-4" />
                </div>
              </div>
              <div className="text-2xl sm:text-3xl font-extrabold text-emerald-700 tracking-tight">
                {formatInr(data.summary.collected_revenue)}
              </div>
              <div className="mt-2.5 pt-2 border-t border-slate-100 flex items-center justify-between text-[11px]">
                <span className="text-emerald-700 font-semibold">Settled at cashier</span>
                <span className="text-slate-400 font-medium">
                  {data.summary.billed_revenue > 0
                    ? `${((data.summary.collected_revenue / data.summary.billed_revenue) * 100).toFixed(1)}% collected`
                    : '100%'}
                </span>
              </div>
            </div>

            {/* Card 4: Outstanding Balance */}
            <div className="p-5 rounded-2xl bg-white border border-slate-200 shadow-xs hover:border-amber-500 transition">
              <div className="flex items-center justify-between text-slate-500 mb-2">
                <span className="text-xs font-bold text-slate-600">Outstanding Balance</span>
                <div className="w-8 h-8 rounded-lg bg-amber-50 text-amber-700 flex items-center justify-center border border-amber-100">
                  <Clock className="w-4 h-4" />
                </div>
              </div>
              <div className={`text-2xl sm:text-3xl font-extrabold tracking-tight ${data.summary.outstanding_balance > 0 ? 'text-amber-700' : 'text-slate-900'}`}>
                {formatInr(data.summary.outstanding_balance)}
              </div>
              <div className="mt-2.5 pt-2 border-t border-slate-100 flex items-center justify-between text-[11px]">
                <span className="text-amber-700 font-semibold">Pending settlement</span>
                <span className="text-slate-400 font-medium">Receivables</span>
              </div>
            </div>
          </div>

          {/* 4. Doctor-wise OPD Consultations & Revenue Breakdown Table */}
          <div className="bg-white border border-slate-200 rounded-2xl shadow-xs overflow-hidden">
            <div className="p-4 sm:p-5 border-b border-slate-200 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-slate-50/50">
              <div>
                <h3 className="font-bold text-sm sm:text-base text-slate-900 flex items-center gap-2">
                  <Stethoscope className="w-4 h-4 text-cyan-600" />
                  Doctor-wise OPD Consultations & Revenue Breakdown
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  Detailed doctor performance, volume metrics, and cashier receipts for the selected period
                </p>
              </div>

              {/* Table Search Filter */}
              <div className="relative w-full sm:w-64">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  placeholder="Search doctor or dept..."
                  value={searchQuery}
                  onChange={e => setSearchQuery(e.target.value)}
                  className="w-full pl-8 pr-3 py-1.5 rounded-xl border border-slate-300 text-xs bg-white text-slate-800 placeholder-slate-400 outline-none focus:border-cyan-600 focus:ring-1 focus:ring-cyan-600"
                />
              </div>
            </div>

            {/* Table Content */}
            {filteredDoctors.length > 0 ? (
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left border-collapse">
                  <thead className="bg-slate-50 text-slate-700 uppercase text-[10px] font-bold tracking-wider border-b border-slate-200">
                    <tr>
                      <th className="py-3 px-4">Doctor</th>
                      <th className="py-3 px-4">Department</th>
                      <th
                        className="py-3 px-4 text-right cursor-pointer hover:text-slate-900"
                        onClick={() => {
                          setSortField('total');
                          setSortAsc(!sortAsc);
                        }}
                      >
                        Total {sortField === 'total' && (sortAsc ? '↑' : '↓')}
                      </th>
                      <th
                        className="py-3 px-4 text-right cursor-pointer hover:text-slate-900"
                        onClick={() => {
                          setSortField('completed');
                          setSortAsc(!sortAsc);
                        }}
                      >
                        Completed {sortField === 'completed' && (sortAsc ? '↑' : '↓')}
                      </th>
                      <th
                        className="py-3 px-4 text-right cursor-pointer hover:text-slate-900"
                        onClick={() => {
                          setSortField('walk_in');
                          setSortAsc(!sortAsc);
                        }}
                      >
                        Walk-ins {sortField === 'walk_in' && (sortAsc ? '↑' : '↓')}
                      </th>
                      <th
                        className="py-3 px-4 text-right cursor-pointer hover:text-slate-900"
                        onClick={() => {
                          setSortField('billed');
                          setSortAsc(!sortAsc);
                        }}
                      >
                        Billed Revenue {sortField === 'billed' && (sortAsc ? '↑' : '↓')}
                      </th>
                      <th
                        className="py-3 px-4 text-right cursor-pointer hover:text-slate-900"
                        onClick={() => {
                          setSortField('collected');
                          setSortAsc(!sortAsc);
                        }}
                      >
                        Collected {sortField === 'collected' && (sortAsc ? '↑' : '↓')}
                      </th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-100 text-slate-700">
                    {filteredDoctors.map((doc, idx) => {
                      const initials = doc.doctor_name
                        .replace('Dr.', '')
                        .trim()
                        .split(' ')
                        .map(n => n[0])
                        .join('')
                        .slice(0, 2)
                        .toUpperCase();

                      return (
                        <tr key={idx} className="hover:bg-cyan-50/30 transition">
                          <td className="py-3 px-4">
                            <div className="flex items-center gap-2.5">
                              <div className="w-7 h-7 rounded-full bg-cyan-100 text-cyan-800 font-bold text-[11px] flex items-center justify-center shrink-0">
                                {initials || 'DR'}
                              </div>
                              <span className="font-semibold text-slate-900">{doc.doctor_name}</span>
                            </div>
                          </td>
                          <td className="py-3 px-4">
                            <span className="inline-block px-2 py-0.5 rounded-md text-[11px] font-medium bg-slate-100 text-slate-700 border border-slate-200">
                              {doc.department_name}
                            </span>
                          </td>
                          <td className="py-3 px-4 text-right font-bold text-slate-900">
                            {doc.total_consultations}
                          </td>
                          <td className="py-3 px-4 text-right">
                            <span className="inline-block px-2 py-0.5 rounded-full font-bold text-emerald-800 bg-emerald-50 border border-emerald-200">
                              {doc.completed_consultations}
                            </span>
                          </td>
                          <td className="py-3 px-4 text-right font-medium text-slate-600">
                            {doc.walk_in_consultations}
                          </td>
                          <td className="py-3 px-4 text-right font-bold text-slate-900">
                            {formatInr(doc.billed_revenue)}
                          </td>
                          <td className="py-3 px-4 text-right font-extrabold text-emerald-700">
                            {formatInr(doc.collected_revenue)}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                  {/* Table Footer with Summary Column Totals */}
                  <tfoot className="bg-slate-50/80 font-bold border-t-2 border-slate-200 text-slate-900">
                    <tr>
                      <td className="py-3 px-4" colSpan={2}>
                        Total ({filteredDoctors.length} Clinicians)
                      </td>
                      <td className="py-3 px-4 text-right">
                        {filteredDoctors.reduce((sum, d) => sum + d.total_consultations, 0)}
                      </td>
                      <td className="py-3 px-4 text-right text-emerald-800">
                        {filteredDoctors.reduce((sum, d) => sum + d.completed_consultations, 0)}
                      </td>
                      <td className="py-3 px-4 text-right">
                        {filteredDoctors.reduce((sum, d) => sum + d.walk_in_consultations, 0)}
                      </td>
                      <td className="py-3 px-4 text-right text-slate-900">
                        {formatInr(filteredDoctors.reduce((sum, d) => sum + d.billed_revenue, 0))}
                      </td>
                      <td className="py-3 px-4 text-right text-emerald-700">
                        {formatInr(filteredDoctors.reduce((sum, d) => sum + d.collected_revenue, 0))}
                      </td>
                    </tr>
                  </tfoot>
                </table>
              </div>
            ) : (
              <div className="py-12 px-4 text-center space-y-2">
                <AlertCircle className="w-8 h-8 text-slate-400 mx-auto" />
                <p className="text-sm font-semibold text-slate-700">No Consultations Recorded</p>
                <p className="text-xs text-slate-500 max-w-md mx-auto">
                  {searchQuery
                    ? `No doctor or department matches "${searchQuery}". Try clearing the search query.`
                    : 'There are no qualifying OPD consultations or consultation invoices recorded in the selected date range and branch scope.'}
                </p>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
};
