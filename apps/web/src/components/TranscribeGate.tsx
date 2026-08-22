import { AlertCircle, AudioWaveform, Loader2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api } from '../lib/api'
import { formatEta } from '../lib/format'
import { useEditor } from '../store/useEditor'

/**
 * The transcription screen.
 *
 * On a CPU-only machine this runs for minutes, which makes it the screen users
 * spend the most time looking at on first run. It is therefore designed rather
 * than spinner-ed: real progress, a real ETA, and an honest explanation of why
 * it takes a while.
 */
export function TranscribeGate() {
  const project = useEditor((s) => s.project)
  const loadProject = useEditor((s) => s.loadProject)

  const [progress, setProgress] = useState(0)
  const [status, setStatus] = useState('starting')
  const [eta, setEta] = useState<number | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [starting, setStarting] = useState(false)
  const stopRef = useRef<(() => void) | null>(null)

  const status_ = project?.transcript_status

  useEffect(() => () => stopRef.current?.(), [])

  if (!project) return null

  const begin = () => {
    setStarting(true)
    setError(null)
    api
      .transcribe(project.id)
      .then((job) => {
        setStarting(false)
        stopRef.current = api.watchJob(
          job.id,
          (j) => {
            setProgress(j.progress)
            setStatus(j.message)
            setEta(j.eta_s)
          },
          (j) => {
            if (j.state === 'failed') setError(j.error ?? 'Transcription failed')
            else void loadProject(project.id)
          },
        )
      })
      .catch((err) => {
        setStarting(false)
        setError(err instanceof Error ? err.message : 'Could not start transcription')
      })
  }

  const running = status_ === 'running' || starting || (progress > 0 && !error)

  return (
    <div className="flex h-full items-center justify-center p-8">
      <div className="w-full max-w-sm text-center">
        <div className="mb-4 inline-flex h-14 w-14 items-center justify-center rounded-2xl bg-ink-850">
          {running ? (
            <Loader2 size={24} className="animate-spin text-accent-400" />
          ) : error ? (
            <AlertCircle size={24} className="text-red-400" />
          ) : (
            <AudioWaveform size={24} className="text-accent-400" />
          )}
        </div>

        {error ? (
          <>
            <h2 className="text-base font-semibold text-ink-50">Transcription failed</h2>
            <p className="mt-1.5 text-xs leading-relaxed text-ink-400">{error}</p>
            <button
              onClick={begin}
              className="mt-5 rounded-lg bg-accent-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-accent-500"
            >
              Try again
            </button>
          </>
        ) : running ? (
          <>
            <h2 className="text-base font-semibold text-ink-50">Transcribing</h2>
            <div className="mt-4 h-1.5 overflow-hidden rounded-full bg-ink-800">
              <div
                className="h-full rounded-full bg-accent-500 transition-[width] duration-500"
                style={{ width: `${Math.max(2, progress * 100)}%` }}
              />
            </div>
            <div className="mt-2 flex items-center justify-between text-[11px] text-ink-400">
              <span>{status}</span>
              <span className="tabular-nums">{formatEta(eta) || `${Math.round(progress * 100)}%`}</span>
            </div>
            <p className="mt-5 text-[11px] leading-relaxed text-ink-500">
              Speech recognition runs locally on your CPU, so nothing leaves this machine.
              That trade costs some time — roughly half the length of the recording.
            </p>
          </>
        ) : (
          <>
            <h2 className="text-base font-semibold text-ink-50">Ready to transcribe</h2>
            <p className="mt-1.5 text-xs leading-relaxed text-ink-400">
              ClearSpeak will transcribe this media so you can edit it as text.
            </p>
            <button
              onClick={begin}
              className="mt-5 rounded-lg bg-accent-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-accent-500"
            >
              Start transcription
            </button>
          </>
        )}
      </div>
    </div>
  )
}
