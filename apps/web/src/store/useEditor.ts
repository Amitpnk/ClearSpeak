import { create } from 'zustand'
import { api } from '../lib/api'
import { computeKeptRanges, invertRanges, totalDuration } from '../lib/edl'
import type {
  FillerReport,
  GapOverride,
  JobView,
  Project,
  SilenceReport,
  StudioStrength,
  TimeRange,
} from '../lib/types'

/**
 * One undo entry. The edit state is small enough (a set of ids plus a handful of
 * gap overrides) that snapshotting it wholesale is simpler and more reliable than
 * modelling inverse operations, and costs a few KB at most.
 */
interface Snapshot {
  removed: Set<number>
  gaps: GapOverride[]
  label: string
}

const MAX_HISTORY = 100

interface EditorState {
  project: Project | null
  peaks: number[]
  loading: boolean
  error: string | null

  // Derived timeline, recomputed locally on every edit for instant feedback.
  removed: Set<number>
  gapOverrides: GapOverride[]
  keptRanges: TimeRange[]
  cutRanges: TimeRange[]
  editedDuration: number

  // Transcript selection
  selection: Set<number>
  anchorId: number | null

  // Undo/redo
  past: Snapshot[]
  future: Snapshot[]

  // Panels
  fillers: FillerReport | null
  silences: SilenceReport | null

  // Jobs
  activeJob: JobView | null
  jobKind: string | null

  // Playback
  currentTime: number
  playing: boolean
  studioEnabled: boolean

  // actions
  loadProject: (id: string) => Promise<void>
  setProject: (p: Project) => void
  recompute: () => void

  selectWord: (id: number, mode: 'replace' | 'range' | 'toggle') => void
  clearSelection: () => void
  selectAll: () => void

  removeSelection: () => void
  restoreSelection: () => void
  toggleWord: (id: number) => void
  removeWordIds: (ids: number[], label: string) => void
  restoreWordIds: (ids: number[], label: string) => void

  undo: () => void
  redo: () => void
  resetEdits: () => Promise<void>

  loadFillers: () => Promise<void>
  loadSilences: (threshold?: number, target?: number) => Promise<void>
  applySilences: (threshold: number, target: number) => void
  clearSilences: () => void

  setCurrentTime: (t: number) => void
  setPlaying: (p: boolean) => void
  setStudioEnabled: (enabled: boolean) => void
  setStudioSettings: (strength: StudioStrength, ml: boolean) => void

  setJob: (job: JobView | null, kind?: string) => void
  persist: () => void
}

let persistTimer: number | undefined

export const useEditor = create<EditorState>((set, get) => ({
  project: null,
  peaks: [],
  loading: false,
  error: null,

  removed: new Set(),
  gapOverrides: [],
  keptRanges: [],
  cutRanges: [],
  editedDuration: 0,

  selection: new Set(),
  anchorId: null,

  past: [],
  future: [],

  fillers: null,
  silences: null,

  activeJob: null,
  jobKind: null,

  currentTime: 0,
  playing: false,
  studioEnabled: false,

  async loadProject(id) {
    set({ loading: true, error: null })
    try {
      const [project, peaksRes] = await Promise.all([api.getProject(id), api.getPeaks(id)])
      set({
        project,
        peaks: peaksRes.peaks,
        removed: new Set(project.edl.removed_word_ids),
        gapOverrides: project.edl.gap_overrides,
        studioEnabled: project.edl.studio_sound.enabled,
        selection: new Set(),
        past: [],
        future: [],
        loading: false,
      })
      get().recompute()
      if (project.transcript_status === 'ready') {
        void get().loadFillers()
        void get().loadSilences()
      }
    } catch (err) {
      set({ error: err instanceof Error ? err.message : 'Failed to load project', loading: false })
    }
  },

  setProject(project) {
    set({
      project,
      removed: new Set(project.edl.removed_word_ids),
      gapOverrides: project.edl.gap_overrides,
      studioEnabled: project.edl.studio_sound.enabled,
    })
    get().recompute()
  },

  recompute() {
    const { project, removed, gapOverrides } = get()
    if (!project?.media) {
      set({ keptRanges: [], cutRanges: [], editedDuration: 0 })
      return
    }
    const duration = project.media.duration
    const kept = computeKeptRanges(project.words, removed, duration, { gapOverrides })
    set({
      keptRanges: kept,
      cutRanges: invertRanges(kept, duration),
      editedDuration: totalDuration(kept),
    })
  },

  // ------------------------------------------------------------- selection

  selectWord(id, mode) {
    const { selection, anchorId, project } = get()
    if (!project) return

    if (mode === 'replace') {
      set({ selection: new Set([id]), anchorId: id })
      return
    }
    if (mode === 'toggle') {
      const next = new Set(selection)
      next.has(id) ? next.delete(id) : next.add(id)
      set({ selection: next, anchorId: id })
      return
    }
    // range: from the anchor to this word, inclusive
    const anchor = anchorId ?? id
    const ids = project.words.map((w) => w.id)
    const a = ids.indexOf(anchor)
    const b = ids.indexOf(id)
    if (a === -1 || b === -1) return
    const [lo, hi] = a < b ? [a, b] : [b, a]
    set({ selection: new Set(ids.slice(lo, hi + 1)), anchorId: anchor })
  },

  clearSelection: () => set({ selection: new Set(), anchorId: null }),
  selectAll: () => {
    const p = get().project
    if (p) set({ selection: new Set(p.words.map((w) => w.id)) })
  },

  // ------------------------------------------------------------- mutations

  removeSelection() {
    const { selection } = get()
    if (selection.size === 0) return
    get().removeWordIds([...selection], `Delete ${selection.size} words`)
    set({ selection: new Set() })
  },

  restoreSelection() {
    const { selection } = get()
    if (selection.size === 0) return
    get().restoreWordIds([...selection], `Restore ${selection.size} words`)
  },

  toggleWord(id) {
    const { removed } = get()
    if (removed.has(id)) get().restoreWordIds([id], 'Restore word')
    else get().removeWordIds([id], 'Delete word')
  },

  removeWordIds(ids, label) {
    const { removed, gapOverrides, past } = get()
    const next = new Set(removed)
    ids.forEach((id) => next.add(id))
    set({
      past: [...past, { removed: new Set(removed), gaps: gapOverrides, label }].slice(-MAX_HISTORY),
      future: [],
      removed: next,
    })
    get().recompute()
    get().persist()
  },

  restoreWordIds(ids, label) {
    const { removed, gapOverrides, past } = get()
    const next = new Set(removed)
    ids.forEach((id) => next.delete(id))
    set({
      past: [...past, { removed: new Set(removed), gaps: gapOverrides, label }].slice(-MAX_HISTORY),
      future: [],
      removed: next,
    })
    get().recompute()
    get().persist()
  },

  undo() {
    const { past, future, removed, gapOverrides } = get()
    if (past.length === 0) return
    const prev = past[past.length - 1]
    set({
      past: past.slice(0, -1),
      future: [...future, { removed: new Set(removed), gaps: gapOverrides, label: prev.label }],
      removed: new Set(prev.removed),
      gapOverrides: prev.gaps,
    })
    get().recompute()
    get().persist()
  },

  redo() {
    const { past, future, removed, gapOverrides } = get()
    if (future.length === 0) return
    const next = future[future.length - 1]
    set({
      future: future.slice(0, -1),
      past: [...past, { removed: new Set(removed), gaps: gapOverrides, label: next.label }],
      removed: new Set(next.removed),
      gapOverrides: next.gaps,
    })
    get().recompute()
    get().persist()
  },

  async resetEdits() {
    const { project } = get()
    if (!project) return
    const updated = await api.resetEdl(project.id)
    set({ past: [], future: [], selection: new Set() })
    get().setProject(updated)
  },

  // ---------------------------------------------------------------- panels

  async loadFillers() {
    const { project } = get()
    if (!project) return
    try {
      set({ fillers: await api.getFillers(project.id) })
    } catch {
      set({ fillers: null })
    }
  },

  async loadSilences(threshold, target) {
    const { project } = get()
    if (!project) return
    try {
      set({ silences: await api.getSilences(project.id, threshold, target) })
    } catch {
      set({ silences: null })
    }
  },

  applySilences(threshold, target) {
    const { project, removed, gapOverrides, past } = get()
    if (!project) return

    const overrides: GapOverride[] = []
    const words = project.words
    for (let i = 0; i < words.length - 1; i++) {
      if (words[i + 1].start - words[i].end > threshold) {
        overrides.push({ after_word_id: words[i].id, target })
      }
    }
    set({
      past: [
        ...past,
        { removed: new Set(removed), gaps: gapOverrides, label: 'Shorten pauses' },
      ].slice(-MAX_HISTORY),
      future: [],
      gapOverrides: overrides,
    })
    get().recompute()
    get().persist()
  },

  clearSilences() {
    const { removed, gapOverrides, past } = get()
    set({
      past: [
        ...past,
        { removed: new Set(removed), gaps: gapOverrides, label: 'Restore pauses' },
      ].slice(-MAX_HISTORY),
      future: [],
      gapOverrides: [],
    })
    get().recompute()
    get().persist()
  },

  // -------------------------------------------------------------- playback

  setCurrentTime: (t) => set({ currentTime: t }),
  setPlaying: (p) => set({ playing: p }),

  setStudioEnabled(enabled) {
    const { project } = get()
    set({ studioEnabled: enabled })
    if (project) void api.toggleStudioSound(project.id, enabled)
  },

  setStudioSettings(strength, ml) {
    const { project } = get()
    if (!project) return
    set({
      project: {
        ...project,
        edl: {
          ...project.edl,
          studio_sound: { ...project.edl.studio_sound, strength, ml_denoise: ml },
        },
      },
    })
  },

  setJob: (job, kind) => set({ activeJob: job, jobKind: kind ?? get().jobKind }),

  /** Debounced write-back. Rapid edits should not mean a request per keystroke. */
  persist() {
    const { project, removed, gapOverrides } = get()
    if (!project) return
    if (persistTimer) window.clearTimeout(persistTimer)
    persistTimer = window.setTimeout(() => {
      void api
        .patchEdl(project.id, {
          removed_word_ids: [...removed],
          gap_overrides: gapOverrides,
        })
        .catch(() => {
          /* the local state stays correct; a later edit will retry */
        })
    }, 400)
  },
}))
