import React, { useState } from 'react'
import {
  CheckCircle2,
  AlertTriangle,
  Clock,
  FileCheck2,
  ShieldAlert,
  GitCompare,
  Layers,
  Search,
  ChevronDown,
  ChevronUp,
  Briefcase,
  DollarSign,
} from 'lucide-react'
import type { DynamicUIBlock } from './types'

interface Props {
  blocks: DynamicUIBlock[]
}

export const DynamicTenderSectionRenderer: React.FC<Props> = ({ blocks }) => {
  const [boqQuery, setBoqQuery] = useState('')
  const [checkedDocs, setCheckedDocs] = useState<Record<number, boolean>>({})
  const [expandedBlocks, setExpandedBlocks] = useState<Record<string, boolean>>({})

  if (!blocks || blocks.length === 0) return null

  const toggleExpand = (id: string) =>
    setExpandedBlocks(prev => ({ ...prev, [id]: !prev[id] }))

  const renderBlock = (block: DynamicUIBlock) => {
    const { id, component, data } = block

    switch (component) {
      case 'decision_summary_cards': {
        const d = data || {}
        return (
          <div className="rounded-xl border border-blue-200 bg-gradient-to-br from-blue-50/70 to-white p-4 space-y-3">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-bold uppercase tracking-wider text-blue-900">
                Verdict: {d.recommendation || 'Conditional'}
              </span>
              {d.reference_number && (
                <span className="text-xs font-mono bg-white border border-blue-200 px-2 py-0.5 rounded text-blue-800">
                  Ref: {d.reference_number}
                </span>
              )}
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 text-xs">
              <div className="bg-white rounded-lg border border-slate-200 p-2.5">
                <div className="text-slate-500 font-medium">Authority</div>
                <div className="font-semibold text-slate-900 mt-0.5">{d.authority || 'NOT SPECIFIED'}</div>
              </div>
              <div className="bg-white rounded-lg border border-slate-200 p-2.5">
                <div className="text-slate-500 font-medium">Submission Deadline</div>
                <div className="font-semibold text-slate-900 mt-0.5">{d.deadline || 'NOT SPECIFIED'}</div>
              </div>
              <div className="bg-white rounded-lg border border-slate-200 p-2.5">
                <div className="text-slate-500 font-medium">Estimated Value</div>
                <div className="font-semibold text-slate-900 mt-0.5">{d.estimated_value || 'NOT SPECIFIED'}</div>
              </div>
            </div>
            {d.rationale && <p className="text-xs text-slate-700 leading-relaxed">{d.rationale}</p>}
          </div>
        )
      }

      case 'chronological_timeline': {
        const items: any[] = Array.isArray(data) ? data : []
        return (
          <div className="relative pl-5 border-l-2 border-blue-200 space-y-3">
            {items.map((m, idx) => (
              <div key={idx} className="relative bg-white rounded-lg border border-slate-200 p-3 text-xs">
                <span className="absolute -left-[27px] top-3.5 w-3 h-3 rounded-full bg-blue-600 border-2 border-white" />
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-slate-900 flex items-center gap-1.5">
                    <Clock className="w-3.5 h-3.5 text-blue-600" />
                    {m.label}
                  </span>
                  {m.page && <span className="text-[11px] text-slate-500">Page {m.page}</span>}
                </div>
                <div className="text-slate-700 mt-1">{m.value}</div>
              </div>
            ))}
          </div>
        )
      }

      case 'financial_exposure_cards': {
        const d = data || {}
        const expItems: any[] = d.exposure_items || []
        return (
          <div className="space-y-3">
            <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3">
              {expItems.map((it, idx) => (
                <div key={idx} className="rounded-lg border border-emerald-200 bg-emerald-50/40 p-3 text-xs">
                  <div className="flex items-center justify-between text-emerald-900 font-semibold">
                    <span className="flex items-center gap-1"><DollarSign className="w-3.5 h-3.5" />{it.item}</span>
                    {it.page && <span className="text-[10px] text-emerald-700">p.{it.page}</span>}
                  </div>
                  <div className="text-sm font-bold text-slate-900 mt-1">{it.amount}</div>
                </div>
              ))}
            </div>
            <div className="rounded-lg border border-amber-200 bg-amber-50/50 p-3 text-xs space-y-1">
              <div><span className="font-semibold text-amber-900">Payment Terms:</span> {d.payment_terms || 'NOT SPECIFIED'}</div>
              <div><span className="font-semibold text-amber-900">Cash-Flow Impact:</span> {d.cashflow_risk_assessment || 'NOT SPECIFIED'}</div>
            </div>
          </div>
        )
      }

      case 'searchable_boq_table': {
        const rows: any[] = Array.isArray(data) ? data : []
        const filtered = rows.filter(r =>
          !boqQuery.trim() ||
          JSON.stringify(r).toLowerCase().includes(boqQuery.trim().toLowerCase())
        )
        const isExpanded = expandedBlocks[id] ?? filtered.length <= 12
        const shown = isExpanded ? filtered : filtered.slice(0, 12)
        return (
          <div className="space-y-2">
            <div className="flex items-center justify-between gap-2">
              <div className="relative flex-1 max-w-xs">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-2.5" />
                <input
                  value={boqQuery}
                  onChange={e => setBoqQuery(e.target.value)}
                  placeholder="Filter BOQ items..."
                  className="w-full pl-8 pr-3 py-1.5 text-xs border border-slate-200 rounded-lg focus:outline-none focus:ring-1 focus:ring-blue-500"
                />
              </div>
              {filtered.length > 12 && (
                <button
                  onClick={() => toggleExpand(id)}
                  className="text-xs text-blue-700 hover:underline flex items-center gap-1"
                >
                  {isExpanded ? <><ChevronUp className="w-3.5 h-3.5" /> Show fewer</> : <><ChevronDown className="w-3.5 h-3.5" /> Show all ({filtered.length})</>}
                </button>
              )}
            </div>
            <div className="overflow-x-auto rounded-lg border border-slate-200">
              <table className="w-full text-left text-xs border-collapse">
                <thead className="bg-slate-50 border-b border-slate-200 text-slate-600 uppercase text-[10px]">
                  <tr>
                    <th className="py-2 px-3">Item</th>
                    <th className="py-2 px-3">Qty</th>
                    <th className="py-2 px-3">Unit</th>
                    <th className="py-2 px-3">Specifications</th>
                    <th className="py-2 px-3">Page</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {shown.map((r, idx) => (
                    <tr key={idx} className="hover:bg-slate-50/60">
                      <td className="py-2 px-3 font-medium text-slate-900">{r.item_name}</td>
                      <td className="py-2 px-3 font-semibold text-blue-900">{r.required_quantity || '-'}</td>
                      <td className="py-2 px-3 text-slate-600">{r.unit_of_measurement || '-'}</td>
                      <td className="py-2 px-3 text-slate-700 max-w-md">{r.technical_specifications}</td>
                      <td className="py-2 px-3 text-slate-500">{r.source_page || '-'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )
      }

      case 'spec_cards':
      case 'technical_comparison_matrix': {
        const items: any[] = Array.isArray(data) ? data : []
        return (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {items.map((it, idx) => (
              <div key={idx} className="rounded-lg border border-slate-200 bg-white p-3 text-xs space-y-1">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-slate-900">{it.item_name}</span>
                  {it.source_page && <span className="text-[10px] text-slate-500">Page {it.source_page}</span>}
                </div>
                <div className="text-slate-700">{it.technical_specifications}</div>
              </div>
            ))}
          </div>
        )
      }

      case 'side_by_side_comparison': {
        const conflicts: any[] = Array.isArray(data) ? data : []
        return (
          <div className="space-y-2.5">
            {conflicts.map((c, idx) => (
              <div key={idx} className="rounded-lg border border-rose-200 bg-rose-50/40 p-3 text-xs space-y-1.5">
                <div className="flex items-center justify-between font-bold text-rose-900">
                  <span className="flex items-center gap-1.5"><GitCompare className="w-4 h-4" />{c.title}</span>
                  <span className="text-[10px] px-2 py-0.5 rounded bg-rose-100 text-rose-800">
                    {c.page_a ? `Page ${c.page_a}` : ''}{c.page_b ? ` vs Page ${c.page_b}` : ''}
                  </span>
                </div>
                <p className="text-slate-800">{c.description}</p>
                {c.prebid_clarification && (
                  <p className="text-[11px] text-rose-800 font-medium">Pre-Bid Query: {c.prebid_clarification}</p>
                )}
              </div>
            ))}
          </div>
        )
      }

      case 'process_flow': {
        const d = data || {}
        const stages: string[] = d.stages || []
        return (
          <div className="rounded-lg border border-slate-200 bg-white p-3.5 text-xs space-y-2.5">
            <div className="flex flex-wrap gap-2">
              <span className="px-2 py-0.5 rounded bg-blue-50 text-blue-800 font-semibold">Bid System: {d.bid_system}</span>
              <span className="px-2 py-0.5 rounded bg-indigo-50 text-indigo-800 font-semibold">Award: {d.award_methodology}</span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {stages.map((st, idx) => (
                <div key={idx} className="px-2.5 py-1.5 rounded-lg border border-slate-200 bg-slate-50 font-medium text-slate-800">
                  {st}
                </div>
              ))}
            </div>
          </div>
        )
      }

      case 'interactive_checklist': {
        const items: any[] = Array.isArray(data) ? data : []
        return (
          <div className="divide-y divide-slate-100 rounded-lg border border-slate-200 bg-white">
            {items.map((it, idx) => (
              <label key={idx} className="flex items-start gap-2.5 p-2.5 text-xs cursor-pointer hover:bg-slate-50">
                <input
                  type="checkbox"
                  checked={!!checkedDocs[idx]}
                  onChange={() => setCheckedDocs(prev => ({ ...prev, [idx]: !prev[idx] }))}
                  className="mt-0.5 rounded border-slate-300"
                />
                <div className="flex-1">
                  <div className={`font-semibold ${checkedDocs[idx] ? 'line-through text-slate-400' : 'text-slate-900'}`}>
                    {it.document}
                  </div>
                  <div className="text-slate-600">{it.requirement}</div>
                </div>
                <span className="text-[10px] px-2 py-0.5 rounded bg-slate-100 text-slate-700 shrink-0">
                  {it.responsible_team} {it.source_page ? `• p.${it.source_page}` : ''}
                </span>
              </label>
            ))}
          </div>
        )
      }

      case 'split_comparison_cards': {
        const d = data || {}
        return (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
            <div className="rounded-lg border border-blue-200 bg-blue-50/30 p-3 space-y-1.5">
              <div className="font-bold text-blue-900 flex items-center gap-1.5"><Briefcase className="w-3.5 h-3.5" /> Bidder Responsibilities</div>
              <ul className="list-disc pl-4 space-y-1 text-slate-700">
                {(d.bidder || []).map((b: string, i: number) => <li key={i}>{b}</li>)}
              </ul>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50/60 p-3 space-y-1.5">
              <div className="font-bold text-slate-900 flex items-center gap-1.5"><Layers className="w-3.5 h-3.5" /> Authority Responsibilities</div>
              <ul className="list-disc pl-4 space-y-1 text-slate-700">
                {(d.authority || []).map((a: string, i: number) => <li key={i}>{a}</li>)}
              </ul>
            </div>
          </div>
        )
      }

      case 'coverage_status_grid': {
        const items: any[] = Array.isArray(data) ? data : []
        return (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-3 gap-2.5 text-xs">
            {items.map((c, idx) => (
              <div key={idx} className="rounded-lg border border-slate-200 bg-white p-2.5 space-y-1">
                <div className="flex items-center justify-between gap-1">
                  <span className="font-bold text-slate-900 flex items-center gap-1">
                    {c.status === 'VERIFIED' ? <CheckCircle2 className="w-3.5 h-3.5 text-emerald-600" /> : <AlertTriangle className="w-3.5 h-3.5 text-amber-600" />}
                    {c.category}
                  </span>
                  <span className="text-[10px] px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-medium">{c.status}</span>
                </div>
                <div className="text-slate-600 text-[11px]">{c.summary}</div>
              </div>
            ))}
          </div>
        )
      }

      case 'requirement_checklist_cards': {
        const items: any[] = Array.isArray(data) ? data : []
        return (
          <div className="space-y-2.5">
            {items.map((c, idx) => {
              const isMand = c.is_mandatory !== false
              return (
                <div key={idx} className="rounded-lg border border-slate-200 bg-white p-3 text-xs space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-bold text-slate-900">{c.category || 'Requirement'}</span>
                    <div className="flex items-center gap-1.5">
                      <span className={`text-[10px] px-2 py-0.5 rounded font-semibold ${isMand ? 'bg-blue-50 text-blue-800' : 'bg-slate-100 text-slate-700'}`}>
                        {isMand ? 'Mandatory' : 'Conditional / Optional'}
                      </span>
                      {c.source_page && <span className="text-[10px] text-slate-500">Page {c.source_page}</span>}
                    </div>
                  </div>
                  <p className="text-slate-800">{c.department_requirement || c.verbatim_evidence || 'NOT SPECIFIED'}</p>
                  {c.supporting_document_required && c.supporting_document_required !== 'NOT SPECIFIED' && (
                    <div className="text-[11px] text-slate-600">
                      <span className="font-semibold">Proof Required:</span> {c.supporting_document_required}
                    </div>
                  )}
                </div>
              )
            })}
          </div>
        )
      }

      case 'risk_severity_cards': {
        const items: any[] = Array.isArray(data) ? data : []
        return (
          <div className="space-y-2.5">
            {items.map((rk, idx) => {
              const lvl = String(rk.risk_level || 'Medium')
              const badgeCls =
                lvl.toLowerCase() === 'high' || lvl.toLowerCase() === 'critical'
                  ? 'bg-rose-100 text-rose-800'
                  : lvl.toLowerCase() === 'low'
                  ? 'bg-emerald-100 text-emerald-800'
                  : 'bg-amber-100 text-amber-800'
              return (
                <div key={idx} className="rounded-lg border border-amber-200 bg-amber-50/30 p-3 text-xs space-y-1.5">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-bold text-slate-900 flex items-center gap-1.5">
                      <ShieldAlert className="w-3.5 h-3.5 text-amber-600" />
                      {rk.risk_title || 'Identified Risk'}
                    </span>
                    <div className="flex items-center gap-1.5">
                      <span className={`text-[10px] px-2 py-0.5 rounded font-semibold ${badgeCls}`}>{lvl} Risk</span>
                      {rk.source_page && <span className="text-[10px] text-slate-500">Page {rk.source_page}</span>}
                    </div>
                  </div>
                  <p className="text-slate-800">{rk.description || rk.verbatim_evidence || 'NOT SPECIFIED'}</p>
                  {rk.impact && <div className="text-[11px] text-slate-700"><span className="font-semibold">Business Impact:</span> {rk.impact}</div>}
                  {rk.mitigation_strategy && <div className="text-[11px] text-blue-900"><span className="font-semibold">Recommended Action:</span> {rk.mitigation_strategy}</div>}
                </div>
              )
            })}
          </div>
        )
      }

      case 'team_task_cards': {
        const items: any[] = Array.isArray(data) ? data : []
        return (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
            {items.map((st, idx) => (
              <div key={idx} className="rounded-lg border border-slate-200 bg-white p-3 text-xs space-y-1.5">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-bold text-slate-900">
                    {st.step_number ? `Step ${st.step_number}: ` : ''}{st.activity || 'Action Item'}
                  </span>
                  {st.priority && (
                    <span className="text-[10px] px-2 py-0.5 rounded bg-indigo-50 text-indigo-800 font-semibold">
                      {st.priority}
                    </span>
                  )}
                </div>
                {st.reason && <p className="text-slate-700">{st.reason}</p>}
                <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-slate-500 pt-1">
                  <span>{st.deadline_or_stage || 'Stage not specified'}</span>
                  {st.relevant_tender_page && <span>Page {st.relevant_tender_page}</span>}
                </div>
              </div>
            ))}
          </div>
        )
      }

      default: {
        const items: any[] = Array.isArray(data) ? data : []
        return (
          <div className="space-y-2 text-xs">
            {items.map((it, idx) => (
              <div key={idx} className="rounded-lg border border-slate-200 bg-white p-3">
                <div className="font-semibold text-slate-900">
                  {it.risk_title || it.category || it.activity || `Item ${idx + 1}`}
                </div>
                <div className="text-slate-700 mt-0.5">
                  {it.description || it.department_requirement || it.reason || JSON.stringify(it)}
                </div>
              </div>
            ))}
          </div>
        )
      }
    }
  }

  return (
    <div className="space-y-6">
      {blocks.map(block => (
        <section key={block.id} className="space-y-2.5">
          <div className="flex items-center justify-between border-b border-slate-200 pb-1.5">
            <h3 className="text-sm font-bold text-slate-900 flex items-center gap-2">
              {block.component === 'risk_severity_cards' ? <ShieldAlert className="w-4 h-4 text-amber-600" /> : <FileCheck2 className="w-4 h-4 text-blue-600" />}
              {block.title}
            </h3>
            <span className="text-[10px] font-mono text-slate-400">{block.component}</span>
          </div>
          {renderBlock(block)}
        </section>
      ))}
    </div>
  )
}
