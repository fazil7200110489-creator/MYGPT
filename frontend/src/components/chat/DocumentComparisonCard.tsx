import React from 'react'
import { FileText, CheckCircle2, AlertTriangle, HelpCircle } from 'lucide-react'
import { AnswerRenderer } from '../AnswerRenderer'

export interface DocumentComparisonData {
  headers?: string[]
  rows?: string[][]
  differences?: string[]
  similarities?: string[]
  missing_info?: string[]
  sources?: string[]
}

export interface DocumentComparisonCardProps {
  data?: {
    compared_documents?: string[]
    comparison_data?: DocumentComparisonData
    cited_sources?: Array<{ source?: string; page?: number | string }>
  }
  content?: string
}

export const DocumentComparisonCard: React.FC<DocumentComparisonCardProps> = ({ data, content }) => {
  const comp = data?.comparison_data
  const docs = data?.compared_documents || comp?.sources || []

  // If structured comparison_data is not present, render the grounded Markdown directly
  if (!comp || !Array.isArray(comp.headers) || !Array.isArray(comp.rows) || comp.rows.length === 0) {
    return (
      <div className="prose prose-sm prose-slate max-w-none">
        <AnswerRenderer content={content || ''} question="" />
      </div>
    )
  }

  const headers = comp.headers
  const rows = comp.rows
  const diffs = comp.differences || []
  const sims = comp.similarities || []
  const missing = comp.missing_info || []

  return (
    <div className="my-2 rounded-2xl border border-slate-200 bg-white p-4 shadow-xs text-slate-800 space-y-4">
      {/* Header: Compared Documents */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
        <div className="flex items-center gap-2">
          <div className="flex h-7 w-7 items-center justify-center rounded-lg bg-indigo-50 text-indigo-600">
            <FileText className="w-4 h-4" />
          </div>
          <div>
            <h4 className="text-sm font-bold text-slate-900">
              Document Comparison ({docs.length} Documents)
            </h4>
            <div className="flex flex-wrap gap-1.5 mt-1">
              {docs.map((name, i) => (
                <span
                  key={i}
                  className="inline-flex items-center px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 text-[11px] font-medium"
                >
                  {name}
                </span>
              ))}
            </div>
          </div>
        </div>
      </div>

      {/* Side-by-Side Comparison Table */}
      <div className="overflow-x-auto rounded-xl border border-slate-200">
        <table className="w-full text-left text-xs border-collapse">
          <thead>
            <tr className="bg-slate-50 border-b border-slate-200 text-[11px] uppercase tracking-wider text-slate-600 font-semibold">
              {headers.map((h, i) => (
                <th key={i} className="py-2.5 px-3 whitespace-nowrap">
                  {h}
                </th>
              ))}
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100">
            {rows.map((row, rIdx) => (
              <tr key={rIdx} className="hover:bg-slate-50/60 align-top">
                {row.map((cell, cIdx) => {
                  const val = String(cell ?? '')
                  const isMissing = val.toLowerCase() === 'not found' || val.toLowerCase() === 'missing'
                  const isDifferent = val.toLowerCase() === 'different'
                  const isMatch = val.toLowerCase() === 'match'

                  return (
                    <td
                      key={cIdx}
                      className={`py-2 px-3 ${
                        cIdx === 0 ? 'font-semibold text-slate-800 bg-slate-50/40' : 'text-slate-700'
                      }`}
                    >
                      {isMatch ? (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-emerald-50 text-emerald-700 text-[11px] font-medium">
                          <CheckCircle2 className="w-3 h-3" /> Match
                        </span>
                      ) : isDifferent ? (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-amber-50 text-amber-700 text-[11px] font-medium">
                          <AlertTriangle className="w-3 h-3" /> Different
                        </span>
                      ) : isMissing ? (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-slate-100 text-slate-500 text-[11px] font-medium">
                          <HelpCircle className="w-3 h-3" /> {val}
                        </span>
                      ) : (
                        val
                      )}
                    </td>
                  )
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {/* Differences, Similarities, Missing Info */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
        {diffs.length > 0 && (
          <div className="rounded-xl border border-amber-200/80 bg-amber-50/40 p-3">
            <h5 className="text-xs font-bold text-amber-900 mb-1.5">Important Differences</h5>
            <ul className="list-disc pl-4 space-y-1 text-xs text-slate-700">
              {diffs.map((d, i) => <li key={i}>{d}</li>)}
            </ul>
          </div>
        )}
        {sims.length > 0 && (
          <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/40 p-3">
            <h5 className="text-xs font-bold text-emerald-900 mb-1.5">Similarities</h5>
            <ul className="list-disc pl-4 space-y-1 text-xs text-slate-700">
              {sims.map((s, i) => <li key={i}>{s}</li>)}
            </ul>
          </div>
        )}
      </div>

      {missing.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-3">
          <h5 className="text-xs font-bold text-slate-800 mb-1.5">Missing / Uncertain Information</h5>
          <ul className="list-disc pl-4 space-y-1 text-xs text-slate-600">
            {missing.map((m, i) => <li key={i}>{m}</li>)}
          </ul>
        </div>
      )}
    </div>
  )
}

