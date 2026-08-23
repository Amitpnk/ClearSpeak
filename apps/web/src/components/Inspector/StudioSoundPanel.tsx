import * as Switch from '@radix-ui/react-switch'
import { Loader2, Sparkles, Wand2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { api } from '../../lib/api'
import { useEditor } from '../../store/useEditor'
import type { StudioStrength } from '../../lib/types'

const STRENGTHS: { value: StudioStrength; label: string; blurb: string }[] = [
  { value: 'subtle', label: 'Subtle', blurb: 'Light touch for already-decent audio' },
  { value: 'balanced', label: 'Balanced', blurb: 'The everyday setting' },
  { value: 'strong', label: 'Strong', blurb: 'For noisy rooms and poor mics' },
]

export function StudioSoundPanel() {
  const project = useEditor((s) => s.project)
  const setProject = useEditor((s) => s.setProject)
  const studioEnabled = useEditor((s) => s.studioEnabled)
  const setStudioEnabled = useEditor((s) => s.setStudioEnabled)

  const [strength, setStrength] = useState<StudioStrength>('balanced')
  const [mlDenoise, setMlDenoise] = useState(false)
  const [mlAvailable, setMlAvailable] = useState(false)
  const [mlHint, setMlHint] = useState('')
  const [rendering, setRendering] = useState(false)
  const [progress, setProgress] = useState(0)
  const [status, setStatus] = useState('')
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    void api
      .studioCapabilities()
      .then((c) => {
        setMlAvailable(c.ml_denoise)
        setMlHint(c.ml_hint)
      })
      .catch(() => setMlAvailable(false))
  }, [])

  useEffect(() => {
    if (project) {
      setStrength(project.edl.studio_sound.strength)
      setMlDenoise(project.edl.studio_sound.ml_denoise)
    }
  }, [project?.id])

  if (!project) return null

  const rendered = Boolean(project.edl.studio_sound.rendered_path)
  // Settings changed since the last render, so the toggle would play stale audio.
  const stale =
    rendered &&
    (project.edl.studio_sound.strength !== strength ||
      project.edl.studio_sound.ml_denoise !== mlDenoise)

  const runRender = () => {
    setRendering(true)
    setError(null)
    setProgress(0)
    api
      .renderStudioSound(project.id, { enabled: true, strength, ml_denoise: mlDenoise })
      .then((job) => {
        api.watchJob(
          job.id,
          (j) => {
            setProgress(j.progress)
            setStatus(j.message)
          },
          async (j) => {
            setRendering(false)
            if (j.state === 'failed') {
              setError(j.error ?? 'Render failed')
              return
            }
            const updated = await api.getProject(project.id)
            setProject(updated)
            setStudioEnabled(true)
          },
        )
      })
      .catch((err) => {
        setRendering(false)
        setError(err instanceof Error ? err.message : 'Render failed')
      })
  }

  return (
    <div className="flex flex-col gap-5 p-4">
      <p className="text-[11px] leading-relaxed text-ink-400">
        Cleans up room noise, evens out the level, and masters to broadcast loudness
        (&minus;16&nbsp;LUFS).
      </p>

      {/* Strength */}
      <div className="flex flex-col gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-ink-300">Strength</span>
        <div className="flex flex-col gap-1">
          {STRENGTHS.map((s) => (
            <button
              key={s.value}
              onClick={() => setStrength(s.value)}
              className={[
                'flex flex-col items-start rounded-lg border px-3 py-2 text-left transition',
                strength === s.value
                  ? 'border-accent-500 bg-accent-500/10'
                  : 'border-ink-800 bg-ink-850 hover:border-ink-700',
              ].join(' ')}
            >
              <span className="text-[13px] font-medium text-ink-100">{s.label}</span>
              <span className="text-[11px] text-ink-400">{s.blurb}</span>
            </button>
          ))}
        </div>
      </div>

      {/* Tier 2 */}
      <div className="flex items-start justify-between gap-3 rounded-lg border border-ink-800 bg-ink-850 px-3 py-2.5">
        <div className="flex flex-col">
          <span className="text-[13px] font-medium text-ink-100">ML denoise</span>
          <span className="text-[11px] text-ink-400">
            {mlAvailable
              ? 'Much better on noisy sources. Slower.'
              : mlHint || 'Optional extra, not installed'}
          </span>
        </div>
        <Switch.Root
          checked={mlDenoise}
          disabled={!mlAvailable}
          onCheckedChange={setMlDenoise}
          className="relative h-5 w-9 shrink-0 rounded-full bg-ink-700 transition data-[state=checked]:bg-accent-600 disabled:cursor-not-allowed disabled:opacity-40"
        >
          <Switch.Thumb className="block h-4 w-4 translate-x-0.5 rounded-full bg-white transition-transform data-[state=checked]:translate-x-[18px]" />
        </Switch.Root>
      </div>

      {error && (
        <p className="rounded-lg border border-red-500/30 bg-red-500/10 p-2.5 text-[11px] text-red-300">
          {error}
        </p>
      )}

      {rendering ? (
        <div className="flex flex-col gap-2">
          <div className="h-1.5 overflow-hidden rounded-full bg-ink-800">
            <div
              className="h-full rounded-full bg-accent-500 transition-[width] duration-300"
              style={{ width: `${Math.max(4, progress * 100)}%` }}
            />
          </div>
          <p className="flex items-center gap-1.5 text-[11px] text-ink-400">
            <Loader2 size={11} className="animate-spin" />
            {status || 'rendering'}
          </p>
        </div>
      ) : (
        <button
          onClick={runRender}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent-600 px-3 py-2.5 text-sm font-semibold text-white transition hover:bg-accent-500"
        >
          <Wand2 size={15} />
          {rendered && !stale ? 'Re-render' : 'Apply Studio Sound'}
        </button>
      )}

      {/* A/B toggle appears only once there is something to compare against. */}
      {rendered && (
        <div className="flex items-center justify-between rounded-lg border border-ink-800 bg-ink-850 px-3 py-2.5">
          <div className="flex flex-col">
            <span className="flex items-center gap-1.5 text-[13px] font-medium text-ink-100">
              <Sparkles size={12} className="text-accent-400" />
              Preview enhanced
            </span>
            <span className="text-[11px] text-ink-400">
              {stale ? 'Settings changed — re-render to hear them' : 'A/B against the original'}
            </span>
          </div>
          <Switch.Root
            checked={studioEnabled}
            onCheckedChange={setStudioEnabled}
            className="relative h-5 w-9 shrink-0 rounded-full bg-ink-700 transition data-[state=checked]:bg-accent-600"
          >
            <Switch.Thumb className="block h-4 w-4 translate-x-0.5 rounded-full bg-white transition-transform data-[state=checked]:translate-x-[18px]" />
          </Switch.Root>
        </div>
      )}
    </div>
  )
}
