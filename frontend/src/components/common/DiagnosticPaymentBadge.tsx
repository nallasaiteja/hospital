import React from 'react';
import { CheckCircle2, AlertCircle, Bed, ShieldCheck, Zap, Clock } from 'lucide-react';

export interface PaymentSummary {
  status: string;
  label: string;
  is_cleared: boolean;
  bed_info?: string | null;
  invoice_number?: string | null;
  total_amount?: string | null;
  balance_amount?: string | null;
}

interface DiagnosticPaymentBadgeProps {
  paymentSummary?: PaymentSummary | null;
  encounterType?: string;
}

export const DiagnosticPaymentBadge: React.FC<DiagnosticPaymentBadgeProps> = ({
  paymentSummary,
  encounterType,
}) => {
  const status = paymentSummary?.status || (encounterType === 'IPD' ? 'IPD_FOLIO' : encounterType === 'EMERGENCY' ? 'EMERGENCY_STAT' : 'PENDING');

  if (status === 'PAID') {
    return (
      <div className="inline-flex flex-col gap-0.5">
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-emerald-50 text-emerald-700 border border-emerald-200 w-fit">
          <CheckCircle2 className="w-3 h-3 text-emerald-600 shrink-0" />
          PAID
        </span>
        {paymentSummary?.invoice_number && (
          <span className="text-[10px] text-slate-400 font-mono">
            {paymentSummary.invoice_number}
          </span>
        )}
      </div>
    );
  }

  if (status === 'IPD_FOLIO') {
    return (
      <div className="inline-flex flex-col gap-0.5">
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-blue-50 text-blue-700 border border-blue-200 w-fit">
          <Bed className="w-3 h-3 text-blue-600 shrink-0" />
          IPD Running Bill
        </span>
        {paymentSummary?.bed_info && (
          <span className="text-[10px] text-slate-500 font-medium">
            {paymentSummary.bed_info}
          </span>
        )}
      </div>
    );
  }

  if (status === 'EMERGENCY_STAT') {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-purple-50 text-purple-700 border border-purple-200 w-fit">
        <Zap className="w-3 h-3 text-purple-600 shrink-0" />
        Emergency STAT
      </span>
    );
  }

  if (status === 'INSURANCE_PREAUTH') {
    return (
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-indigo-50 text-indigo-700 border border-indigo-200 w-fit">
        <ShieldCheck className="w-3 h-3 text-indigo-600 shrink-0" />
        Cashless TPA
      </span>
    );
  }

  if (status === 'PARTIAL') {
    return (
      <div className="inline-flex flex-col gap-0.5">
        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-amber-50 text-amber-800 border border-amber-300 w-fit">
          <Clock className="w-3 h-3 text-amber-600 shrink-0" />
          {paymentSummary?.label || 'Partial Payment'}
        </span>
        {paymentSummary?.invoice_number && (
          <span className="text-[10px] text-slate-400 font-mono">
            {paymentSummary.invoice_number}
          </span>
        )}
      </div>
    );
  }

  return (
    <div className="inline-flex flex-col gap-0.5">
      <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-bold bg-rose-50 text-rose-700 border border-rose-200 w-fit">
        <AlertCircle className="w-3 h-3 text-rose-600 shrink-0" />
        {paymentSummary?.label || 'Payment Pending'}
      </span>
      {paymentSummary?.invoice_number && (
        <span className="text-[10px] text-slate-400 font-mono">
          {paymentSummary.invoice_number}
        </span>
      )}
    </div>
  );
};

