import React, { useRef, useEffect, useState } from 'react'
import { Send, Paperclip, X, FileSpreadsheet, FileText, FileCode, File, Loader2, Plus, Upload } from 'lucide-react'

export interface StagedFileStatus {
  status?: 'staged' | 'uploading' | 'uploaded' | 'error'
  error?: string
}

export interface ChatInputProps {
  value: string
  onChange: (val: string) => void
  onSend: () => void
  isLoading: boolean
  isUploading: boolean
  stagedFiles: File[]
  stagedFileStatuses?: Record<string, StagedFileStatus>
  onAddFiles: (files: File[]) => void
  onRemoveFile: (index: number) => void
  placeholder?: string
}

function getFileTypeLabel(name: string): string {
  const lower = name.toLowerCase()
  if (lower.endsWith('.xlsx') || lower.endsWith('.xls')) return 'Excel'
  if (lower.endsWith('.csv')) return 'CSV'
  if (lower.endsWith('.pdf')) return 'PDF'
  if (lower.endsWith('.docx') || lower.endsWith('.doc')) return 'Word'
  if (lower.endsWith('.txt')) return 'Text'
  if (['.py', '.js', '.ts', '.html', '.css', '.json'].some(ext => lower.endsWith(ext))) return 'Code'
  return 'File'
}

export const ChatInput: React.FC<ChatInputProps> = ({
  value,
  onChange,
  onSend,
  isLoading,
  isUploading,
  stagedFiles,
  stagedFileStatuses = {},
  onAddFiles,
  onRemoveFile,
  placeholder = "Message MYGPT... (e.g. 'Compare these two invoices', 'Summarize this document')"
}) => {
  const textareaRef = useRef<HTMLTextAreaElement | null>(null)
  const fileInputRef = useRef<HTMLInputElement | null>(null)
  const [isDragging, setIsDragging] = useState(false)

  // Auto-resize textarea
  useEffect(() => {
    if (textareaRef.current) {
      textareaRef.current.style.height = 'auto'
      const scrollHeight = textareaRef.current.scrollHeight
      textareaRef.current.style.height = `${Math.min(scrollHeight, 200)}px`
    }
  }, [value])

  const handleKeyDown = (e: React.KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      if ((value.trim() || stagedFiles.length > 0) && !isLoading && !isUploading) {
        onSend()
      }
    }
  }

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    if (e.target.files && e.target.files.length > 0) {
      onAddFiles(Array.from(e.target.files))
      if (fileInputRef.current) {
        fileInputRef.current.value = ''
      }
    }
  }

  const handleDragOver = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    e.stopPropagation()
    if (!isLoading && !isUploading) {
      setIsDragging(true)
    }
  }

  const handleDragLeave = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    e.stopPropagation()
    setIsDragging(false)
  }

  const handleDrop = (e: React.DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    e.stopPropagation()
    setIsDragging(false)
    if (isLoading || isUploading) return
    if (e.dataTransfer.files && e.dataTransfer.files.length > 0) {
      onAddFiles(Array.from(e.dataTransfer.files))
    }
  }

  const canSubmit = (value.trim().length > 0 || stagedFiles.length > 0) && !isLoading && !isUploading

  return (
    <div className="w-full max-w-4xl mx-auto px-4 pb-4">
      {/* Container with multi-file drag-and-drop */}
      <div
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        className={`relative rounded-2xl border bg-white/95 backdrop-blur-xl shadow-lg transition-all focus-within:border-slate-400 focus-within:shadow-xl ${
          isDragging ? 'border-blue-500 ring-2 ring-blue-200 bg-blue-50/30' : 'border-slate-200/90'
        }`}
      >
        {isDragging && (
          <div className="absolute inset-0 z-10 flex items-center justify-center rounded-2xl bg-blue-50/90 border-2 border-dashed border-blue-400 pointer-events-none">
            <div className="flex items-center gap-2 text-blue-700 font-semibold text-sm">
              <Upload className="w-4 h-4" />
              <span>Drop multiple files to attach</span>
            </div>
          </div>
        )}

        {/* Staged Files Preview */}
        {stagedFiles.length > 0 && (
          <div className="flex flex-wrap items-center gap-2 p-3 pb-2 border-b border-slate-100">
            {stagedFiles.map((file, idx) => {
              const lower = file.name.toLowerCase()
              const isExcel = lower.endsWith('.xlsx') || lower.endsWith('.xls') || lower.endsWith('.csv')
              const isCode = ['.py', '.js', '.ts', '.html', '.css', '.json'].some(ext => lower.endsWith(ext))
              const isDoc = ['.pdf', '.docx', '.doc', '.txt'].some(ext => lower.endsWith(ext))
              const typeLabel = getFileTypeLabel(file.name)
              const fKey = `${file.name}:${file.size}`
              const st = stagedFileStatuses[fKey]
              const statusLabel = st?.status === 'uploading'
                ? 'Uploading...'
                : st?.status === 'uploaded'
                  ? 'Uploaded'
                  : st?.status === 'error'
                    ? (st.error || 'Failed')
                    : 'Ready'

              return (
                <div
                  key={`${file.name}-${file.size}-${idx}`}
                  className={`flex items-center gap-2 rounded-xl border px-2.5 py-1.5 text-xs shadow-2xs ${
                    st?.status === 'error'
                      ? 'bg-rose-50 border-rose-200 text-rose-800'
                      : 'bg-slate-50 border-slate-200/80 text-slate-700'
                  }`}
                >
                  <div className={`p-1 rounded-md ${
                    isExcel ? 'bg-emerald-100 text-emerald-700' :
                    isCode ? 'bg-indigo-100 text-indigo-700' :
                    isDoc ? 'bg-blue-100 text-blue-700' : 'bg-slate-200 text-slate-700'
                  }`}>
                    {isExcel ? <FileSpreadsheet className="h-3.5 w-3.5" /> :
                     isCode ? <FileCode className="h-3.5 w-3.5" /> :
                     isDoc ? <FileText className="h-3.5 w-3.5" /> : <File className="h-3.5 w-3.5" />}
                  </div>
                  <div className="flex flex-col">
                    <span className="font-semibold text-slate-800 truncate max-w-[180px]" title={file.name}>
                      {file.name}
                    </span>
                    <span className="text-[10px] text-slate-500">
                      {typeLabel} • {(file.size / 1024).toFixed(1)} KB •{' '}
                      <span className={st?.status === 'error' ? 'text-rose-600 font-semibold' : st?.status === 'uploaded' ? 'text-emerald-600 font-semibold' : ''}>
                        {statusLabel}
                      </span>
                    </span>
                  </div>
                  <button
                    type="button"
                    onClick={() => onRemoveFile(idx)}
                    disabled={isUploading}
                    title={`Remove ${file.name}`}
                    className="ml-1 p-0.5 rounded-full hover:bg-slate-200 text-slate-400 hover:text-slate-600 transition-colors disabled:opacity-40"
                  >
                    <X className="h-3.5 w-3.5" />
                  </button>
                </div>
              )
            })}
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={isLoading || isUploading}
              className="inline-flex items-center gap-1 rounded-xl border border-dashed border-slate-300 px-2.5 py-1.5 text-[11px] font-medium text-slate-600 hover:bg-slate-50 hover:border-slate-400 transition-colors disabled:opacity-50"
              title="Add more files"
            >
              <Plus className="h-3 w-3" />
              <span>Add more</span>
            </button>
          </div>
        )}

        {/* Text Input Row */}
        <div className="flex items-end gap-2 p-3">
          {/* File Attachment Button */}
          <button
            type="button"
            onClick={() => fileInputRef.current?.click()}
            disabled={isLoading || isUploading}
            className="flex h-9 w-9 shrink-0 items-center justify-center rounded-xl text-slate-400 hover:bg-slate-100 hover:text-slate-700 transition-colors disabled:opacity-50"
            title="Attach one or more documents or spreadsheets"
          >
            <Paperclip className="h-4.5 w-4.5" />
          </button>
          <input
            ref={fileInputRef}
            type="file"
            multiple
            accept=".xlsx,.xls,.csv,.pdf,.docx,.doc,.txt,.py,.js,.ts,.html,.css"
            onChange={handleFileChange}
            className="hidden"
          />

          {/* Auto-growing Textarea */}
          <textarea
            ref={textareaRef}
            rows={1}
            value={value}
            onChange={(e) => onChange(e.target.value)}
            onKeyDown={handleKeyDown}
            disabled={isLoading}
            placeholder={placeholder}
            className="flex-1 max-h-[200px] resize-none border-0 bg-transparent py-1.5 text-sm text-slate-900 placeholder:text-slate-400 focus:outline-none focus:ring-0 disabled:opacity-60"
          />

          {/* Send Button */}
          <button
            type="button"
            onClick={onSend}
            disabled={!canSubmit}
            className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-xl transition-all ${
              canSubmit
                ? 'bg-slate-900 text-white hover:bg-slate-800 shadow-sm'
                : 'bg-slate-100 text-slate-400 cursor-not-allowed'
            }`}
            title="Send message (Enter)"
          >
            {isLoading || isUploading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <Send className="h-4 w-4" />
            )}
          </button>
        </div>
      </div>

      {/* Footer note */}
      <div className="mt-1.5 text-center text-[10px] text-slate-400">
        MYGPT runs locally on your machine. All documents and conversations remain confidential.
      </div>
    </div>
  )
}
