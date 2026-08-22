import { AlertTriangle, Clapperboard, Loader2, Trash2, Upload } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import { formatTime } from '../lib/format'
import type { Health, ProjectSummary } from '../lib/types'

export function StartScreen({ onOpen }: { onOpen: (id: string) => void }) {
  const [projects, setProjects] = useState<ProjectSummary[]>([])
  const [health, setHealth] = useState<Health | null>(null)
  const [uploading, setUploading] = useState(false)
  const [progress, setProgress] = useState(0)
  const [error, setError] = useState<string | null>(null)
  const [dragging, setDragging] = useState(false)
  const inputRef = useRef<HTMLInputElement>(null)

  const refresh = () => api.listProjects().then(setProjects).catch(() => setProjects([]))

  useEffect(() => {
    void refresh()
    void api.health().then(setHealth).catch(() => setHealth(null))
  }, [])

  const upload = async (file: File) => {
    setUploading(true)
    setError(null)
    setProgress(0)
    try {
      const project = await api.uploadProject(file, setProgress)
      onOpen(project.id)
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Upload failed')
      setUploading(false)
    }
  }

  const ffmpegMissing = health !== null && !health.ffmpeg

  return (
    <div className="flex h-full items-center justify-center overflow-y-auto p-8">
      <div className="w-full max-w-lg">
        <header className="mb-8 text-center">
          <div className="mb-3 inline-flex h-12 w-12 items-center justify-center rounded-xl bg-accent-600">
            <Clapperboard size={22} className="text-white" />
          </div>
          <h1 className="text-2xl font-semibold tracking-tight text-ink-50">ClearSpeak</h1>
          <p className="mt-1 text-sm text-ink-400">Edit video by editing text.</p>
        </header>

        {/* A missing toolchain should say so plainly, not fail on first upload. */}
        {ffmpegMissing && (
          <div className="mb-5 flex gap-2.5 rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5">
            <AlertTriangle size={16} className="mt-0.5 shrink-0 text-amber-400" />
            <div className="text-xs text-amber-200/90">
              <p className="font-semibold">ffmpeg was not found</p>
              <p className="mt-1 text-amber-200/70">
                Install it with <code className="font-mono">winget install Gyan.FFmpeg</code>, then
                restart the API.
              </p>
            </div>
          </div>
        )}

        {/* Dropzone */}
        <div
          onDragOver={(e) => {
            e.preventDefault()
            setDragging(true)
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={(e) => {
            e.preventDefault()
            setDragging(false)
            const file = e.dataTransfer.files[0]
            if (file) void upload(file)
          }}
          onClick={() => !uploading && inputRef.current?.click()}
          className={[
            'flex cursor-pointer flex-col items-center gap-3 rounded-2xl border-2 border-dashed p-10 transition',
            dragging
              ? 'border-accent-500 bg-accent-500/10'
              : 'border-ink-700 bg-ink-900 hover:border-ink-600 hover:bg-ink-850',
            uploading && 'pointer-events-none',
          ]
            .filter(Boolean)
            .join(' ')}
        >
          {uploading ? (
            <>
              <Loader2 size={22} className="animate-spin text-accent-400" />
              <div className="w-full max-w-xs">
                <div className="h-1.5 overflow-hidden rounded-full bg-ink-800">
                  <div
                    className="h-full rounded-full bg-accent-500 transition-[width]"
                    style={{ width: `${Math.max(3, progress * 100)}%` }}
                  />
                </div>
                <p className="mt-2 text-center text-xs text-ink-400">
                  Uploading… {Math.round(progress * 100)}%
                </p>
              </div>
            </>
          ) : (
            <>
              <Upload size={22} className="text-ink-400" />
              <div className="text-center">
                <p className="text-sm font-medium text-ink-100">Drop a video or audio file</p>
                <p className="mt-0.5 text-xs text-ink-400">or click to browse</p>
              </div>
            </>
          )}
          <input
            ref={inputRef}
            type="file"
            accept="video/*,audio/*"
            className="hidden"
            onChange={(e) => {
              const file = e.target.files?.[0]
              if (file) void upload(file)
            }}
          />
        </div>

        {error && (
          <p className="mt-3 rounded-lg border border-red-500/30 bg-red-500/10 p-2.5 text-xs text-red-300">
            {error}
          </p>
        )}

        {projects.length > 0 && (
          <section className="mt-8">
            <h2 className="mb-2 text-xs font-semibold uppercase tracking-wide text-ink-400">
              Recent projects
            </h2>
            <ul className="flex flex-col gap-1">
              {projects.map((p) => (
                <li key={p.id}>
                  <div className="group flex items-center gap-3 rounded-lg border border-ink-800 bg-ink-900 px-3 py-2.5 transition hover:border-ink-700 hover:bg-ink-850">
                    <button
                      onClick={() => onOpen(p.id)}
                      className="flex min-w-0 flex-1 items-center gap-3 text-left"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="truncate text-[13px] font-medium text-ink-100">{p.name}</p>
                        <p className="text-[11px] text-ink-500">
                          {p.duration ? formatTime(p.duration) : '—'}
                          {p.transcript_status === 'ready' && ' · transcribed'}
                          {p.transcript_status === 'running' && ' · transcribing…'}
                          {p.transcript_status === 'failed' && ' · transcription failed'}
                        </p>
                      </div>
                    </button>
                    <button
                      onClick={async () => {
                        await api.deleteProject(p.id)
                        void refresh()
                      }}
                      // Invisible controls must not be clickable -- an accidental hit
                      // on a hidden delete button destroys a project irreversibly.
                      className="pointer-events-none rounded p-1.5 text-ink-500 opacity-0 transition hover:bg-ink-750 hover:text-red-400 focus-visible:pointer-events-auto focus-visible:opacity-100 group-hover:pointer-events-auto group-hover:opacity-100"
                      title="Delete project"
                    >
                      <Trash2 size={13} />
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </section>
        )}

        {health && (
          <p className="mt-6 text-center text-[10px] text-ink-600">
            Whisper model: {health.whisper_model} · runs locally on your machine
          </p>
        )}
      </div>
    </div>
  )
}
