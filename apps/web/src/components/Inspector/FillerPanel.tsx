import { AlertTriangle, Sparkles, Undo2 } from 'lucide-react'
import { useMemo, useState } from 'react'
import { formatDuration, pluralize } from '../../lib/format'
import { useEditor } from '../../store/useEditor'
import type { FillerGroup, FillerTier } from '../../lib/types'

const TIER_META: Record<FillerTier, { label: string; color: string; blurb: string }> = {
  a: {
    label: 'Filler sounds',
    color: 'var(--color-filler-a)',
    blurb: 'Never real words. Safe to remove all.',
  },
  c: {
    label: 'Repeated words',
    color: 'var(--color-filler-c)',
    blurb: 'Stutters and double-words. Only the first of each pair is removed.',
  },
  b: {
    label: 'Sometimes filler',
    color: 'var(--color-filler-b)',
    blurb: 'These are often real words. Review before removing.',
  },
}

export function FillerPanel() {
  const fillers = useEditor((s) => s.fillers)
  const removed = useEditor((s) => s.removed)
  const removeWordIds = useEditor((s) => s.removeWordIds)
  const restoreWordIds = useEditor((s) => s.restoreWordIds)
  const [busy, setBusy] = useState(false)

  const byTier = useMemo(() => {
    const out: Record<FillerTier, FillerGroup[]> = { a: [], b: [], c: [] }
    fillers?.groups.forEach((g) => out[g.tier].push(g))
    return out
  }, [fillers])

  if (!fillers) {
    return <p className="p-4 text-sm text-ink-400">Transcribe the media to find filler words.</p>
  }

  if (fillers.total_count === 0) {
    return (
      <div className="flex flex-col items-center gap-2 p-8 text-center">
        <Sparkles size={22} className="text-accent-500" />
        <p className="text-sm font-medium text-ink-100">No filler words found</p>
        <p className="text-xs text-ink-400">This transcript is already clean.</p>
      </div>
    )
  }

  const groupIds = (g: FillerGroup) => g.candidates.flatMap((c) => c.word_ids)
  const isGroupRemoved = (g: FillerGroup) => {
    const ids = groupIds(g)
    return ids.length > 0 && ids.every((id) => removed.has(id))
  }

  const autoGroups = [...byTier.a, ...byTier.c]
  const autoIds = autoGroups.flatMap(groupIds)
  const autoRemaining = autoIds.filter((id) => !removed.has(id))
  const autoSeconds = autoGroups.reduce((sum, g) => sum + g.total_duration, 0)

  return (
    <div className="flex flex-col gap-4 p-4">
      {/* One-click action, scoped to the tiers that are safe to auto-remove. */}
      <button
        disabled={busy || autoRemaining.length === 0}
        onClick={() => {
          setBusy(true)
          removeWordIds(autoRemaining, 'Remove filler words')
          setBusy(false)
        }}
        className="flex w-full items-center justify-center gap-2 rounded-lg bg-accent-600 px-3 py-2.5 text-sm font-semibold text-white transition hover:bg-accent-500 disabled:cursor-not-allowed disabled:bg-ink-800 disabled:text-ink-500"
      >
        <Sparkles size={15} />
        {autoRemaining.length === 0
          ? 'Filler words removed'
          : `Remove ${autoRemaining.length} filler ${pluralize(autoRemaining.length, 'word')}`}
      </button>

      {autoRemaining.length > 0 && (
        <p className="-mt-2 text-center text-[11px] text-ink-400">
          saves about {formatDuration(autoSeconds)}
        </p>
      )}

      {(['a', 'c', 'b'] as FillerTier[]).map((tier) => {
        const groups = byTier[tier]
        if (groups.length === 0) return null
        const meta = TIER_META[tier]

        return (
          <section key={tier} className="flex flex-col gap-2">
            <header className="flex items-center gap-2">
              <span className="h-2 w-2 rounded-full" style={{ background: meta.color }} />
              <h3 className="text-xs font-semibold uppercase tracking-wide text-ink-300">
                {meta.label}
              </h3>
            </header>

            {/* The safety message for contextual words, stated plainly. */}
            {tier === 'b' && (
              <div className="flex gap-2 rounded-lg border border-filler-b/25 bg-[color:var(--color-filler-b)]/8 p-2.5">
                <AlertTriangle
                  size={14}
                  className="mt-0.5 shrink-0"
                  style={{ color: meta.color }}
                />
                <p className="text-[11px] leading-relaxed text-ink-300">
                  These are often real words, so they are never removed automatically. Remove
                  them one group at a time.
                </p>
              </div>
            )}

            <ul className="flex flex-col gap-1">
              {groups.map((group) => {
                const ids = groupIds(group)
                const gone = isGroupRemoved(group)
                return (
                  <li key={group.label}>
                    <div className="group flex items-center gap-2 rounded-lg px-2 py-1.5 transition hover:bg-ink-850">
                      <span
                        className={[
                          'flex-1 truncate font-mono text-[13px]',
                          gone ? 'text-ink-500 line-through' : 'text-ink-100',
                        ].join(' ')}
                      >
                        {group.label}
                      </span>
                      <span className="rounded bg-ink-800 px-1.5 py-0.5 font-mono text-[10px] tabular-nums text-ink-300">
                        {group.count}
                      </span>
                      <button
                        onClick={() =>
                          gone
                            ? restoreWordIds(ids, `Restore "${group.label}"`)
                            : removeWordIds(ids, `Remove "${group.label}"`)
                        }
                        className={[
                          'rounded px-2 py-1 text-[11px] font-medium transition',
                          gone
                            ? 'text-ink-400 hover:bg-ink-750 hover:text-ink-100'
                            : // opacity-0 alone would leave an INVISIBLE but clickable
                              // button here -- a stray click would silently remove a
                              // whole filler group, which is the exact failure the
                              // tier design exists to prevent. Disable hit-testing too.
                              'text-accent-400 opacity-0 pointer-events-none group-hover:opacity-100 group-hover:pointer-events-auto focus-visible:opacity-100 focus-visible:pointer-events-auto hover:bg-ink-750',
                        ].join(' ')}
                      >
                        {gone ? <Undo2 size={12} /> : 'Remove'}
                      </button>
                    </div>

                    {/* Context for the judgement call, shown where it is needed. */}
                    {tier === 'b' && !gone && (
                      <p className="ml-2 truncate pb-1 text-[10px] italic text-ink-500">
                        {group.candidates[0]?.context}
                      </p>
                    )}
                  </li>
                )
              })}
            </ul>
          </section>
        )
      })}
    </div>
  )
}
