import React from 'react'
import { FileSpreadsheet, CheckCircle2, AlertTriangle, HelpCircle, Calculator } from 'lucide-react'

export interface ReconciliationCardProps {
  reconciliationData?: any
  multiCalcData?: any
}

export const ReconciliationCard: React.FC<ReconciliationCardProps> = ({
  reconciliationData,
  multiCalcData,
}) => {
  if (multiCalcData && Array.isArray(multiCalcData.per_file)) {
    return (
      <div className="my-2 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs text-slate-800 space-y-3">
        <div className="flex items-center gap-2 border-b border-slate-100 pb-2.5">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600">
            <Calculator className="w-4 h-4" />
          </div>
          <div>
            <h4 className="text-sm font-bold text-slate-900">Multi-Workbook Calculation Summary</h4>
            <p className="text-[11px] text-slate-500">Deterministic Python Decimal aggregation</p>
          </div>
        </div>

        <div className="overflow-x-auto rounded-xl border border-slate-200">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase tracking-wider text-slate-600 font-semibold">
                <th className="py-2 px-3">Workbook</th>
                <th className="py-2 px-3">Worksheet</th>
                <th className="py-2 px-3">Column</th>
                <th className="py-2 px-3 text-right">Records</th>
                <th className="py-2 px-3 text-right">Total</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {multiCalcData.per_file.map((pf: any, idx: number) => (
                <tr key={idx} className="hover:bg-slate-50/60">
                  <td className="py-2 px-3 font-medium text-slate-800">{pf.filename}</td>
                  <td className="py-2 px-3 text-slate-600">{pf.worksheet}</td>
                  <td className="py-2 px-3 text-slate-600">{pf.column}</td>
                  <td className="py-2 px-3 text-right text-slate-700">{pf.record_count}</td>
                  <td className="py-2 px-3 text-right font-bold text-slate-900">{pf.total_formatted}</td>
                </tr>
              ))}
              {multiCalcData.compatible_for_combined && multiCalcData.combined_total_formatted && (
                <tr className="bg-emerald-50/60 font-bold text-emerald-900">
                  <td className="py-2 px-3" colSpan={4}>Combined Total</td>
                  <td className="py-2 px-3 text-right">{multiCalcData.combined_total_formatted}</td>
                </tr>
              )}
            </tbody>
          </table>
        </div>
      </div>
    )
  }

  if (!reconciliationData) return null

  const mismatches: any[] = reconciliationData.mismatches || []
  const missingA: any[] = reconciliationData.missing_in_b_records || []
  const missingB: any[] = reconciliationData.missing_in_a_records || []

  return (
    <div className="my-2 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs text-slate-800 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
        <div className="flex items-center gap-2.5">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-blue-50 text-blue-600">
            <FileSpreadsheet className="w-4 h-4" />
          </div>
          <div>
            <h4 className="text-sm font-bold text-slate-900">Dynamic Dataset Reconciliation</h4>
            <p className="text-[11px] text-slate-500">
              {reconciliationData.file_a} ({reconciliationData.key_a}) ↔ {reconciliationData.file_b} ({reconciliationData.key_b})
            </p>
          </div>
        </div>
        <span className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 text-[11px] font-medium">
          Key Confidence: {reconciliationData.key_confidence}
        </span>
      </div>

      {/* Metrics */}
      <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
        <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/40 p-2.5">
          <div className="text-[10px] font-semibold uppercase text-emerald-800 flex items-center gap-1">
            <CheckCircle2 className="w-3 h-3" /> Exact Matches
          </div>
          <div className="text-lg font-extrabold text-emerald-900 mt-0.5">{reconciliationData.exact_match_count ?? 0}</div>
        </div>
        <div className="rounded-xl border border-amber-200/80 bg-amber-50/40 p-2.5">
          <div className="text-[10px] font-semibold uppercase text-amber-800 flex items-center gap-1">
            <AlertTriangle className="w-3 h-3" /> Mismatches
          </div>
          <div className="text-lg font-extrabold text-amber-900 mt-0.5">{reconciliationData.value_mismatch_count ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-2.5">
          <div className="text-[10px] font-semibold uppercase text-slate-600 flex items-center gap-1">
            <HelpCircle className="w-3 h-3" /> Missing in B
          </div>
          <div className="text-lg font-extrabold text-slate-900 mt-0.5">{reconciliationData.missing_in_b_count ?? 0}</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-2.5">
          <div className="text-[10px] font-semibold uppercase text-slate-600 flex items-center gap-1">
            <HelpCircle className="w-3 h-3" /> Missing in A
          </div>
          <div className="text-lg font-extrabold text-slate-900 mt-0.5">{reconciliationData.missing_in_a_count ?? 0}</div>
        </div>
      </div>

      {mismatches.length > 0 && (
        <div className="overflow-x-auto rounded-xl border border-slate-200">
          <table className="w-full text-left text-xs border-collapse">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase text-slate-600 font-semibold">
                <th className="py-2 px-3">Identifier</th>
                <th className="py-2 px-3">Type</th>
                <th className="py-2 px-3">{reconciliationData.file_a}</th>
                <th className="py-2 px-3">{reconciliationData.file_b}</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {mismatches.slice(0, 25).map((m, idx) => (
                <tr key={idx} className="hover:bg-slate-50/60">
                  <td className="py-2 px-3 font-medium text-slate-800">{m.identifier}</td>
                  <td className="py-2 px-3 text-amber-700 font-medium">{m.mismatch_type}</td>
                  <td className="py-2 px-3 text-slate-700">{m.column_a}: {m.value_a} (row {m.row_a})</td>
                  <td className="py-2 px-3 text-slate-700">{m.column_b}: {m.value_b} (row {m.row_b})</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {(missingA.length > 0 || missingB.length > 0) && (
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          {missingA.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3">
              <div className="font-bold text-slate-800 mb-1">Only in {reconciliationData.file_a} ({missingA.length})</div>
              <ul className="list-disc pl-4 space-y-0.5 text-slate-700">
                {missingA.slice(0, 10).map((r, i) => (
                  <li key={i}>{r.identifier} (Sheet {r.worksheet}, Row {r.row})</li>
                ))}
              </ul>
            </div>
          )}
          {missingB.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-slate-50/60 p-3">
              <div className="font-bold text-slate-800 mb-1">Only in {reconciliationData.file_b} ({missingB.length})</div>
              <ul className="list-disc pl-4 space-y-0.5 text-slate-700">
                {missingB.slice(0, 10).map((r, i) => (
                  <li key={i}>{r.identifier} (Sheet {r.worksheet}, Row {r.row})</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      )}
    </div>
  )
}

