/**
 * Client-side mirror of apps/api/clearspeak/edit/edl.py.
 *
 * Why duplicate it: deleting a word must update the player and the waveform in
 * the same frame. A server round-trip per keystroke would make the editor feel
 * laggy and dead. The server stays authoritative for export; this copy exists
 * purely so the UI can react instantly.
 *
 * The two implementations MUST agree. The rules they share:
 *   - a pause between two words that were neighbours in the source is preserved
 *   - a hole left by a deleted word is a cut, and is never bridged
 */

import type { GapOverride, TimeRange, Word } from './types'

const EPSILON = 1e-3

export function mergeRanges(ranges: TimeRange[]): TimeRange[] {
  const usable = ranges.filter((r) => r.end - r.start > EPSILON).sort((a, b) => a.start - b.start)
  if (usable.length === 0) return []

  const merged: TimeRange[] = [{ ...usable[0] }]
  for (const cur of usable.slice(1)) {
    const last = merged[merged.length - 1]
    if (cur.start <= last.end + EPSILON) {
      if (cur.end > last.end) last.end = cur.end
    } else {
      merged.push({ ...cur })
    }
  }
  return merged
}

export interface ComputeOptions {
  padS?: number
  gapOverrides?: GapOverride[]
}

export function computeKeptRanges(
  words: Word[],
  removed: Set<number>,
  duration: number,
  options: ComputeOptions = {},
): TimeRange[] {
  const { padS = 0.025, gapOverrides = [] } = options

  if (words.length === 0) {
    return duration > 0 ? [{ start: 0, end: duration }] : []
  }

  const gapTargets = new Map(gapOverrides.map((g) => [g.after_word_id, g.target]))
  const kept: TimeRange[] = []
  let prevKept: Word | null = null
  let prevIndex: number | null = null

  words.forEach((word, idx) => {
    if (removed.has(word.id)) return

    let start = word.start
    let end = word.end

    // Neighbours in the source, or is there deleted material between them?
    const wasAdjacent = prevIndex !== null && prevIndex === idx - 1

    if (prevKept === null) {
      start = Math.max(0, start - padS)
    } else if (wasAdjacent) {
      const gap = start - prevKept.end
      const target = gapTargets.get(prevKept.id)
      if (target !== undefined && gap > target) {
        start = Math.max(prevKept.end, start - target)
      } else if (gap > 0) {
        start = prevKept.end // preserve natural speech rhythm
      }
    } else {
      start = Math.max(0, start - padS) // a genuine cut edge
    }

    end = duration > 0 ? Math.min(duration, end + padS) : end + padS

    kept.push({ start, end })
    prevKept = word
    prevIndex = idx
  })

  return mergeRanges(kept)
}

export function totalDuration(ranges: TimeRange[]): number {
  return ranges.reduce((sum, r) => sum + (r.end - r.start), 0)
}

export function invertRanges(ranges: TimeRange[], duration: number): TimeRange[] {
  if (duration <= 0) return []
  if (ranges.length === 0) return [{ start: 0, end: duration }]

  const gaps: TimeRange[] = []
  let cursor = 0
  for (const r of ranges) {
    if (r.start > cursor + EPSILON) gaps.push({ start: cursor, end: r.start })
    cursor = Math.max(cursor, r.end)
  }
  if (cursor < duration - EPSILON) gaps.push({ start: cursor, end: duration })
  return gaps
}

/** Source time -> edited-timeline time. Null when `t` sits inside a cut. */
export function sourceToEdited(ranges: TimeRange[], t: number): number | null {
  let elapsed = 0
  for (const r of ranges) {
    if (t < r.start) return null
    if (t <= r.end) return elapsed + (t - r.start)
    elapsed += r.end - r.start
  }
  return null
}

/** Edited-timeline time -> source time. Drives scrubbing on the edited timeline. */
export function editedToSource(ranges: TimeRange[], t: number): number | null {
  let elapsed = 0
  for (const r of ranges) {
    const len = r.end - r.start
    if (t <= elapsed + len) return r.start + (t - elapsed)
    elapsed += len
  }
  return ranges.length ? ranges[ranges.length - 1].end : null
}

/**
 * Where playback should resume from source time `t`.
 * Returns t unchanged if already in kept material, the next range start if inside
 * a cut, and null if past the end.
 */
export function nextKeptTime(ranges: TimeRange[], t: number): number | null {
  for (const r of ranges) {
    if (t < r.start) return r.start
    if (t <= r.end) return t
  }
  return null
}

/** True when a source time falls inside kept material. */
export function isKept(ranges: TimeRange[], t: number): boolean {
  return ranges.some((r) => t >= r.start && t <= r.end)
}

/** The word under a given source time, for karaoke-style highlighting. */
export function wordAtTime(words: Word[], t: number): Word | null {
  // Binary search: this runs on every timeupdate, ~4x/second, over 10k+ words.
  let lo = 0
  let hi = words.length - 1
  while (lo <= hi) {
    const mid = (lo + hi) >> 1
    const w = words[mid]
    if (t < w.start) hi = mid - 1
    else if (t > w.end) lo = mid + 1
    else return w
  }
  return null
}
