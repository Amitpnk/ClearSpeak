import { memo } from 'react'
import type { Word } from '../../lib/types'

interface Props {
  word: Word
  removed: boolean
  selected: boolean
  active: boolean
  onPointerDown: (e: React.PointerEvent) => void
  onPointerEnter: () => void
  onDoubleClick: () => void
}

/**
 * One word.
 *
 * Removed words stay in the DOM, struck through and dimmed, rather than
 * disappearing. That is a deliberate product decision: an edit you can see and
 * click to undo is far less frightening than text that vanishes, and it makes
 * the transcript a record of what was said rather than only what survived.
 *
 * Memoized because a 10k-word transcript re-renders on every playhead tick.
 */
export const WordSpan = memo(function WordSpan({
  word,
  removed,
  selected,
  active,
  onPointerDown,
  onPointerEnter,
  onDoubleClick,
}: Props) {
  const classes = ['relative rounded px-[3px] py-[1px] transition-colors duration-100 cursor-text']

  if (removed) {
    classes.push('text-ink-600 line-through decoration-ink-600/70')
  } else if (selected) {
    classes.push('bg-accent-500/30 text-ink-50')
  } else if (active) {
    // Karaoke highlight for the word currently playing.
    classes.push('bg-accent-500/20 text-white')
  } else {
    classes.push('text-ink-200 hover:bg-ink-800')
  }

  // Filler tiers are colour-coded by how safe removal is. Tier B gets a dashed
  // underline rather than a solid one -- visually "needs a decision", not "wrong".
  if (!removed && word.filler_tier) {
    if (word.filler_tier === 'a') {
      classes.push('underline decoration-[color:var(--color-filler-a)] decoration-2 underline-offset-[3px]')
    } else if (word.filler_tier === 'b') {
      classes.push(
        'underline decoration-dashed decoration-[color:var(--color-filler-b)] decoration-[1.5px] underline-offset-[3px]',
      )
    } else {
      classes.push('underline decoration-[color:var(--color-filler-c)] decoration-2 underline-offset-[3px]')
    }
  }

  return (
    <span
      data-word-id={word.id}
      className={classes.join(' ')}
      onPointerDown={onPointerDown}
      onPointerEnter={onPointerEnter}
      onDoubleClick={onDoubleClick}
      title={
        word.filler_tier === 'b'
          ? `"${word.filler_label}" — sometimes a real word. Double-click to remove.`
          : undefined
      }
    >
      {word.text}{' '}
    </span>
  )
})
