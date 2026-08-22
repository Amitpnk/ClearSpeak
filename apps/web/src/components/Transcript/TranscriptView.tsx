import { useEffect, useMemo, useRef, useState } from 'react'
import { wordAtTime } from '../../lib/edl'
import { useEditor } from '../../store/useEditor'
import type { Word } from '../../lib/types'
import { WordSpan } from './WordSpan'

/**
 * The transcript IS the timeline.
 *
 * Rendered as spans rather than a rich-text editor: the document is a fixed word
 * array whose only mutation is delete/restore, so ProseMirror or Lexical would be
 * fighting the model rather than helping. Drag-selection plus a delete key is the
 * whole interaction, and it stays fast because deleted words are only restyled,
 * never removed from the DOM.
 */
export function TranscriptView({ onSeek }: { onSeek: (t: number) => void }) {
  const project = useEditor((s) => s.project)
  const removed = useEditor((s) => s.removed)
  const selection = useEditor((s) => s.selection)
  const currentTime = useEditor((s) => s.currentTime)
  const selectWord = useEditor((s) => s.selectWord)
  const removeSelection = useEditor((s) => s.removeSelection)
  const restoreSelection = useEditor((s) => s.restoreSelection)
  const clearSelection = useEditor((s) => s.clearSelection)
  const selectAll = useEditor((s) => s.selectAll)
  const undo = useEditor((s) => s.undo)
  const redo = useEditor((s) => s.redo)
  const toggleWord = useEditor((s) => s.toggleWord)

  const containerRef = useRef<HTMLDivElement>(null)
  const dragging = useRef(false)
  const [followPlayhead, setFollowPlayhead] = useState(true)

  const words = project?.words ?? []
  const activeWord = useMemo(() => wordAtTime(words, currentTime), [words, currentTime])

  // Group words into paragraphs so long transcripts stay readable.
  const paragraphs = useMemo(() => {
    if (!project) return []
    if (project.segments.length > 0) {
      const byId = new Map(words.map((w) => [w.id, w]))
      return project.segments.map((seg) => ({
        id: seg.id,
        start: seg.start,
        words: seg.word_ids.map((id) => byId.get(id)).filter(Boolean) as Word[],
      }))
    }
    // No segments: chunk on long pauses.
    const out: { id: number; start: number; words: Word[] }[] = []
    let cur: Word[] = []
    words.forEach((w, i) => {
      cur.push(w)
      const next = words[i + 1]
      if (!next || next.start - w.end > 1.2) {
        out.push({ id: out.length, start: cur[0].start, words: cur })
        cur = []
      }
    })
    return out
  }, [project, words])

  // Keep the playing word in view, but yield to the user the moment they scroll.
  useEffect(() => {
    if (!followPlayhead || !activeWord || !containerRef.current) return
    const el = containerRef.current.querySelector(`[data-word-id="${activeWord.id}"]`)
    if (!el) return
    const rect = el.getBoundingClientRect()
    const box = containerRef.current.getBoundingClientRect()
    if (rect.top < box.top + 60 || rect.bottom > box.bottom - 60) {
      el.scrollIntoView({ block: 'center', behavior: 'smooth' })
    }
  }, [activeWord, followPlayhead])

  // Editing keys. Scoped to the transcript pane so they never fight a text field.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement
      if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable) return

      const mod = e.metaKey || e.ctrlKey

      if (mod && e.key.toLowerCase() === 'z') {
        e.preventDefault()
        e.shiftKey ? redo() : undo()
      } else if (mod && e.key.toLowerCase() === 'a') {
        e.preventDefault()
        selectAll()
      } else if (e.key === 'Delete' || e.key === 'Backspace') {
        if (selection.size > 0) {
          e.preventDefault()
          removeSelection()
        }
      } else if (e.key === 'Escape') {
        clearSelection()
      } else if (mod && e.key.toLowerCase() === 'r') {
        if (selection.size > 0) {
          e.preventDefault()
          restoreSelection()
        }
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [selection, removeSelection, restoreSelection, clearSelection, selectAll, undo, redo])

  if (!project) return null

  if (words.length === 0) {
    return (
      <div className="flex h-full items-center justify-center p-8 text-center">
        <p className="max-w-xs text-sm text-ink-400">
          The transcript will appear here once the media has been transcribed.
        </p>
      </div>
    )
  }

  return (
    <div
      ref={containerRef}
      className="h-full overflow-y-auto px-6 py-5 leading-[2.1] select-none"
      onScroll={() => setFollowPlayhead(false)}
      onPointerUp={() => {
        dragging.current = false
      }}
    >
      {paragraphs.map((para) => (
        <p key={para.id} className="mb-5 text-[15px]">
          {para.words.map((word) => (
            <WordSpan
              key={word.id}
              word={word}
              removed={removed.has(word.id)}
              selected={selection.has(word.id)}
              active={activeWord?.id === word.id}
              onPointerDown={(e) => {
                dragging.current = true
                if (e.shiftKey) selectWord(word.id, 'range')
                else if (e.metaKey || e.ctrlKey) selectWord(word.id, 'toggle')
                else {
                  selectWord(word.id, 'replace')
                  // A plain click is also a seek -- clicking text to jump there is
                  // the interaction that makes this feel like editing video.
                  setFollowPlayhead(true)
                  onSeek(word.start)
                }
              }}
              onPointerEnter={() => {
                if (dragging.current) selectWord(word.id, 'range')
              }}
              onDoubleClick={() => toggleWord(word.id)}
            />
          ))}
        </p>
      ))}

      <div className="h-24" />
    </div>
  )
}
