import { useCallback, useEffect, useRef, useState } from 'react'
import { ExternalLink, FileText, Loader2, Paperclip, Trash2, Upload, X } from 'lucide-react'
import {
  deleteSessionScheduleAttachment,
  fetchSessionScheduleAttachments,
  uploadSessionScheduleAttachments,
  type SessionScheduleAttachment,
} from '../../services/sessionSchedule'
import { toast } from '../../hooks/useToast'
import { viewPatientDocument } from '../ui/PatientDocumentAttachmentPreview'

const IMAGE_NAME = /\.(png|jpe?g|gif|webp|bmp)$/i

function formatSize(bytes?: number): string {
  if (!bytes) return ''
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function UploadButton({
  busy,
  disabled,
  onFiles,
}: {
  busy?: boolean
  disabled?: boolean
  onFiles: (files: File[]) => void
}) {
  const inputRef = useRef<HTMLInputElement>(null)
  return (
    <>
      <input
        ref={inputRef}
        type="file"
        multiple
        className="hidden"
        aria-label="Choose attachments"
        onChange={(e) => {
          const files = Array.from(e.target.files || [])
          e.target.value = ''
          if (files.length) onFiles(files)
        }}
      />
      <button
        type="button"
        disabled={busy || disabled}
        onClick={() => inputRef.current?.click()}
        className="inline-flex items-center gap-1.5 rounded-md border border-primary/30 bg-white px-3 py-1.5 text-xs font-semibold text-primary hover:bg-primary/5 disabled:opacity-50"
      >
        {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Upload className="h-3.5 w-3.5" />}
        {busy ? 'Uploading…' : 'Upload files'}
      </button>
    </>
  )
}

/** File picker for a session that is not saved yet; the parent uploads after creating it. */
export function PendingSessionAttachments({
  files,
  onChange,
  disabled,
}: {
  files: File[]
  onChange: (files: File[]) => void
  disabled?: boolean
}) {
  return (
    <div className="space-y-2">
      <UploadButton disabled={disabled} onFiles={(added) => onChange([...files, ...added])} />
      {files.length ? (
        <ul className="divide-y divide-slate-100 rounded-md border border-slate-200">
          {files.map((file, idx) => (
            <li key={`${file.name}-${idx}`} className="flex items-center gap-2 px-3 py-2">
              <Paperclip className="h-4 w-4 shrink-0 text-slate-400" />
              <span className="min-w-0 flex-1 truncate text-sm text-slate-700" title={file.name}>
                {file.name}
              </span>
              <span className="shrink-0 text-xs text-slate-500">{formatSize(file.size)}</span>
              <button
                type="button"
                disabled={disabled}
                onClick={() => onChange(files.filter((_, i) => i !== idx))}
                className="shrink-0 rounded p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700 disabled:opacity-50"
                aria-label={`Remove ${file.name}`}
              >
                <X className="h-4 w-4" />
              </button>
            </li>
          ))}
        </ul>
      ) : null}
      <p className="text-xs text-slate-500">
        Pictures or documents. Uploaded as private files when the session is created.
      </p>
    </div>
  )
}

/** Attachments of a saved session: list, upload and remove. Changes apply immediately. */
export function SessionScheduleAttachments({
  name,
  onCountChange,
}: {
  name: string
  onCountChange?: (count: number) => void
}) {
  const [items, setItems] = useState<SessionScheduleAttachment[]>([])
  const [canWrite, setCanWrite] = useState(false)
  const [loading, setLoading] = useState(true)
  const [uploading, setUploading] = useState(false)
  const [removing, setRemoving] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)

  const load = useCallback(async () => {
    const res = await fetchSessionScheduleAttachments(name)
    setItems(res.attachments)
    setCanWrite(res.can_write)
    setError(null)
    return res.attachments.length
  }, [name])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    load()
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Failed to load attachments')
      })
      .finally(() => {
        if (!cancelled) setLoading(false)
      })
    return () => {
      cancelled = true
    }
  }, [load])

  const refresh = async () => {
    try {
      onCountChange?.(await load())
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Failed to load attachments')
    }
  }

  const handleUpload = async (files: File[]) => {
    setUploading(true)
    try {
      const failed = await uploadSessionScheduleAttachments(name, files)
      const uploaded = files.length - failed.length
      if (uploaded) toast.success(`${uploaded} file${uploaded === 1 ? '' : 's'} uploaded`)
      failed.forEach((f) => toast.error(`${f.fileName}: ${f.message}`))
      await refresh()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to upload attachments')
    } finally {
      setUploading(false)
    }
  }

  const handleRemove = async (item: SessionScheduleAttachment) => {
    if (!window.confirm(`Remove "${item.file_name}"? This cannot be undone.`)) return
    setRemoving(item.name)
    try {
      await deleteSessionScheduleAttachment(item.name)
      toast.success('Attachment removed')
      await refresh()
    } catch (err) {
      toast.error(err instanceof Error ? err.message : 'Failed to remove attachment')
    } finally {
      setRemoving(null)
    }
  }

  return (
    <div className="space-y-3">
      {error ? <p className="text-sm text-red-700">{error}</p> : null}
      {loading ? (
        <p className="text-sm text-slate-500">Loading attachments…</p>
      ) : items.length ? (
        <ul className="divide-y divide-slate-100 rounded-md border border-slate-200">
          {items.map((item) => (
            <li key={item.name} className="flex items-center gap-3 px-3 py-2">
              {IMAGE_NAME.test(item.file_name) ? (
                <img
                  src={item.file_url}
                  alt=""
                  loading="lazy"
                  className="h-10 w-10 shrink-0 rounded border border-slate-200 object-cover"
                />
              ) : (
                <FileText className="h-5 w-5 shrink-0 text-slate-400" />
              )}
              <div className="min-w-0 flex-1">
                <p className="truncate text-sm font-medium text-slate-800" title={item.file_name}>
                  {item.file_name}
                </p>
                <p className="truncate text-xs text-slate-500">
                  {[formatSize(item.file_size), item.uploaded_by, new Date(item.creation.replace(' ', 'T')).toLocaleDateString('en-GB')]
                    .filter(Boolean)
                    .join(' · ')}
                </p>
              </div>
              <button
                type="button"
                onClick={() => viewPatientDocument(item.file_url)}
                className="inline-flex shrink-0 items-center gap-1 rounded-md border border-primary/30 px-2.5 py-1 text-xs font-medium text-primary hover:bg-primary/5"
              >
                <ExternalLink className="h-3 w-3" />
                View
              </button>
              {canWrite ? (
                <button
                  type="button"
                  disabled={removing === item.name}
                  onClick={() => void handleRemove(item)}
                  className="shrink-0 rounded p-1 text-slate-400 hover:bg-red-50 hover:text-red-700 disabled:opacity-50"
                  aria-label={`Remove ${item.file_name}`}
                >
                  <Trash2 className="h-4 w-4" />
                </button>
              ) : null}
            </li>
          ))}
        </ul>
      ) : !error ? (
        <p className="text-sm text-slate-500">No attachments yet.</p>
      ) : null}
      {canWrite ? <UploadButton busy={uploading} onFiles={(files) => void handleUpload(files)} /> : null}
    </div>
  )
}
