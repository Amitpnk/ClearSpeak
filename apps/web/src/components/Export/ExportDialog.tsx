import * as Dialog from '@radix-ui/react-dialog'
import { Check, Download, FileText, Film, Loader2, Music, X } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../../lib/api'
import { formatDuration, formatTime } from '../../lib/format'
import { useEditor } from '../../store/useEditor'
import type { ExportEstimate, ExportFormat } from '../../lib/types'

const FORMATS: { value: ExportFormat; label: string; hint: string; icon: typeof Film }[] = [
  { value: 'mp4', label: 'Video', hint: 'MP4 · H.264', icon: Film },
  { value: 'mp3', label: 'Audio', hint: 'MP3', icon: Music },
  { value: 'wav', label: 'Audio', hint: 'WAV · lossless', icon: Music },
  { value: 'srt', label: 'Subtitles', hint: 'SRT', icon: FileText },
]

export function ExportDialog({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const project = useEditor((s) => s.project)
  const studioEnabled = useEditor((s) => s.studioEnabled)

  const [format, setFormat] = useState<ExportFormat>('mp4')
  const [estimate, setEstimate] = useState<ExportEstimate | null>(null)
  const [running, setRunning] = useState(false)
  const [progress, setProgress] = useState(0)
  const [status, setStatus] = useState('')
  const [done, setDone] = useState<{ filename: string } | null>(null)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    if (!open || !project) return
    setDone(null)
    setError(null)
    void api.exportEstimate(project.id).then(setEstimate).catch(() => setEstimate(null))
  }, [open, project])

  useEffect(() => {
    if (project && !project.media?.has_video && format === 'mp4') setFormat('mp3')
  }, [project, format])

  if (!project) return null

  const start = () => {
    setRunning(true)
    setError(null)
    setProgress(0)
    setDone(null)

    api
      .startExport(project.id, format, studioEnabled)
      .then((job) => {
        api.watchJob(
          job.id,
          (j) => {
            setProgress(j.progress)
            setStatus(j.message)
          },
          (j) => {
            setRunning(false)
            if (j.state === 'failed') {
              setError(j.error ?? 'Export failed')
            } else {
              setDone({ filename: String(j.result?.filename ?? '') })
            }
          },
        )
      })
      .catch((err) => {
        setRunning(false)
        setError(err instanceof Error ? err.message : 'Export failed')
      })
  }

  const available = FORMATS.filter((f) => f.value !== 'mp4' || project.media?.has_video)

  return (
    <Dialog.Root open={open} onOpenChange={onOpenChange}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-50 bg-black/70 backdrop-blur-sm" />
        <Dialog.Content className="fixed left-1/2 top-1/2 z-50 w-[min(460px,92vw)] -translate-x-1/2 -translate-y-1/2 rounded-2xl border border-ink-700 bg-ink-900 p-6 shadow-2xl">
          <div className="mb-5 flex items-start justify-between">
            <div>
              <Dialog.Title className="text-lg font-semibold text-ink-50">Export</Dialog.Title>
              <Dialog.Description className="mt-0.5 text-xs text-ink-400">
                Renders the edited timeline to a new file.
              </Dialog.Description>
            </div>
            <Dialog.Close className="rounded-md p-1 text-ink-400 transition hover:bg-ink-800 hover:text-ink-100">
              <X size={16} />
            </Dialog.Close>
          </div>

          {/* What the export will actually contain. */}
          {estimate && (
            <div className="mb-5 grid grid-cols-3 gap-2 rounded-xl border border-ink-800 bg-ink-850 p-3">
              <Stat label="Original" value={formatTime(estimate.source_duration)} />
              <Stat label="Edited" value={formatTime(estimate.edited_duration)} accent />
              <Stat label="Removed" value={formatDuration(estimate.removed_duration)} />
            </div>
          )}

          <div className="mb-5 grid grid-cols-2 gap-2">
            {available.map(({ value, label, hint, icon: Icon }) => (
              <button
                key={value}
                onClick={() => setFormat(value)}
                className={[
                  'flex items-center gap-2.5 rounded-lg border px-3 py-2.5 text-left transition',
                  format === value
                    ? 'border-accent-500 bg-accent-500/10'
                    : 'border-ink-800 bg-ink-850 hover:border-ink-700',
                ].join(' ')}
              >
                <Icon size={16} className={format === value ? 'text-accent-400' : 'text-ink-400'} />
                <div className="min-w-0">
                  <p className="text-[13px] font-medium text-ink-100">{label}</p>
                  <p className="truncate text-[10px] text-ink-400">{hint}</p>
                </div>
              </button>
            ))}
          </div>

          {studioEnabled && format !== 'srt' && (
            <p className="mb-4 rounded-lg bg-accent-600/10 px-3 py-2 text-[11px] text-accent-400">
              Studio Sound will be applied to the exported audio.
            </p>
          )}

          {error && (
            <p className="mb-4 rounded-lg border border-red-500/30 bg-red-500/10 p-2.5 text-[11px] text-red-300">
              {error}
            </p>
          )}

          {done ? (
            <a
              href={api.downloadUrl(project.id, done.filename)}
              download={done.filename}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent-600 px-3 py-2.5 text-sm font-semibold text-white transition hover:bg-accent-500"
            >
              <Download size={15} />
              Download {done.filename}
            </a>
          ) : running ? (
            <div className="flex flex-col gap-2">
              <div className="h-1.5 overflow-hidden rounded-full bg-ink-800">
                <div
                  className="h-full rounded-full bg-accent-500 transition-[width] duration-300"
                  style={{ width: `${Math.max(4, progress * 100)}%` }}
                />
              </div>
              <p className="flex items-center gap-1.5 text-[11px] text-ink-400">
                <Loader2 size={11} className="animate-spin" />
                {status || 'rendering'} · {Math.round(progress * 100)}%
              </p>
            </div>
          ) : (
            <button
              onClick={start}
              disabled={estimate?.edited_duration === 0}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent-600 px-3 py-2.5 text-sm font-semibold text-white transition hover:bg-accent-500 disabled:cursor-not-allowed disabled:bg-ink-800 disabled:text-ink-500"
            >
              <Check size={15} />
              Export {format.toUpperCase()}
            </button>
          )}
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  )
}

function Stat({ label, value, accent }: { label: string; value: string; accent?: boolean }) {
  return (
    <div className="flex flex-col">
      <span className="text-[10px] uppercase tracking-wide text-ink-500">{label}</span>
      <span
        className={[
          'font-mono text-sm tabular-nums',
          accent ? 'text-accent-400' : 'text-ink-100',
        ].join(' ')}
      >
        {value}
      </span>
    </div>
  )
}
