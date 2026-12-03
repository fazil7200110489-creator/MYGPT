import React, { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { TenderIntelligenceCard } from './components/chat/TenderIntelligenceCard'
import type { MasterTenderReport } from './components/tender/types'

declare global {
  interface Window {
    renderMygptReport?: (report: MasterTenderReport) => void
  }
}

const EmbedReportApp: React.FC = () => {
  const [report, setReport] = useState<MasterTenderReport | null>(null)

  useEffect(() => {
    window.renderMygptReport = (incoming: MasterTenderReport) => {
      if (incoming && typeof incoming === 'object') {
        setReport(incoming)
      }
    }

    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return
      const data = event.data
      if (data && data.type === 'MYGPT_RENDER_REPORT' && data.report) {
        setReport(data.report as MasterTenderReport)
      }
    }

    window.addEventListener('message', onMessage)
    if (window.parent && window.parent !== window) {
      window.parent.postMessage({ type: 'MYGPT_EMBED_READY' }, window.location.origin)
    }

    return () => {
      window.removeEventListener('message', onMessage)
      delete window.renderMygptReport
    }
  }, [])

  if (!report) {
    return (
      <div className="flex flex-col items-center justify-center min-h-[380px] text-slate-500 text-sm">
        <div className="w-8 h-8 border-4 border-blue-600 border-t-transparent rounded-full animate-spin mb-3" />
        <div className="font-semibold text-slate-700">Initializing MYGPT 11-Dimension Report...</div>
      </div>
    )
  }

  return <TenderIntelligenceCard report={report} />
}

const rootEl = document.getElementById('root')
if (rootEl) {
  createRoot(rootEl).render(<EmbedReportApp />)
}

