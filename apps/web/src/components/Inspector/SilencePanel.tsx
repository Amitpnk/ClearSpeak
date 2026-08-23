import * as Slider from '@radix-ui/react-slider'
import { Scissors, Undo2 } from 'lucide-react'
import { useEffect, useState } from 'react'
import { formatDuration, pluralize } from '../../lib/format'
import { useEditor } from '../../store/useEditor'

export function SilencePanel() {
  const silences = useEditor((s) => s.silences)
  const gapOverrides = useEditor((s) => s.gapOverrides)
  const loadSilences = useEditor((s) => s.loadSilences)
  const applySilences = useEditor((s) => s.applySilences)
  const clearSilences = useEditor((s) => s.clearSilences)
  const project = useEditor((s) => s.project)

  const [threshold, setThreshold] = useState(0.6)
  const [target, setTarget] = useState(0.25)

  // Re-query as the sliders move so the savings figure is always truthful.
  useEffect(() => {
    if (!project || project.transcript_status !== 'ready') return
    const id = window.setTimeout(() => void loadSilences(threshold, target), 250)
    return () => window.clearTimeout(id)
  }, [threshold, target, project, loadSilences])

  if (!project || project.transcript_status !== 'ready') {
    return <p className="p-4 text-sm text-ink-400">Transcribe the media to find long pauses.</p>
  }

  const applied = gapOverrides.length > 0

  return (
    <div className="flex flex-col gap-5 p-4">
      <div className="flex flex-col gap-4">
        <SliderRow
          label="Shorten pauses longer than"
          value={threshold}
          min={0.3}
          max={3}
          step={0.1}
          onChange={setThreshold}
        />
        <SliderRow
          label="Down to"
          value={target}
          min={0.05}
          max={1}
          step={0.05}
          onChange={setTarget}
        />
      </div>

      {/* Why pauses are shortened rather than removed. */}
      <p className="rounded-lg bg-ink-850 p-2.5 text-[11px] leading-relaxed text-ink-400">
        Pauses are shortened, never removed. Speech with every gap stripped out sounds
        rushed and is tiring to listen to.
      </p>

      {silences && (
        <div className="flex items-baseline justify-between rounded-lg border border-ink-800 bg-ink-850 px-3 py-2.5">
          <div>
            <p className="font-mono text-lg tabular-nums text-ink-50">
              {formatDuration(silences.total_savings)}
            </p>
            <p className="text-[11px] text-ink-400">
              across {silences.gaps.length} {pluralize(silences.gaps.length, 'pause')}
            </p>
          </div>
          <span className="text-[11px] text-ink-500">would be saved</span>
        </div>
      )}

      {applied ? (
        <button
          onClick={clearSilences}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-ink-800 px-3 py-2.5 text-sm font-medium text-ink-200 transition hover:bg-ink-750"
        >
          <Undo2 size={15} />
          Restore original pauses
        </button>
      ) : (
        <button
          disabled={!silences || silences.gaps.length === 0}
          onClick={() => applySilences(threshold, target)}
          className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent-600 px-3 py-2.5 text-sm font-semibold text-white transition hover:bg-accent-500 disabled:cursor-not-allowed disabled:bg-ink-800 disabled:text-ink-500"
        >
          <Scissors size={15} />
          Shorten {silences?.gaps.length ?? 0} {pluralize(silences?.gaps.length ?? 0, 'pause')}
        </button>
      )}
    </div>
  )
}

function SliderRow({
  label,
  value,
  min,
  max,
  step,
  onChange,
}: {
  label: string
  value: number
  min: number
  max: number
  step: number
  onChange: (v: number) => void
}) {
  return (
    <div className="flex flex-col gap-2">
      <div className="flex items-baseline justify-between">
        <label className="text-xs text-ink-300">{label}</label>
        <span className="font-mono text-xs tabular-nums text-ink-100">{value.toFixed(2)}s</span>
      </div>
      <Slider.Root
        value={[value]}
        min={min}
        max={max}
        step={step}
        onValueChange={([v]) => onChange(v)}
        className="relative flex h-4 w-full touch-none items-center"
      >
        <Slider.Track className="relative h-1 w-full grow rounded-full bg-ink-700">
          <Slider.Range className="absolute h-full rounded-full bg-accent-500" />
        </Slider.Track>
        <Slider.Thumb className="block h-3.5 w-3.5 rounded-full bg-ink-100 shadow transition hover:bg-white focus:outline-none focus-visible:ring-2 focus-visible:ring-accent-500" />
      </Slider.Root>
    </div>
  )
}
