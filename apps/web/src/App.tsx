import { ArrowLeft, Download, Redo2, RotateCcw, Undo2 } from 'lucide-react'
import { useCallback, useEffect, useState } from 'react'
import { ExportDialog } from './components/Export/ExportDialog'
import { Inspector } from './components/Inspector/Inspector'
import { StartScreen } from './components/StartScreen'
import { TranscribeGate } from './components/TranscribeGate'
import { TranscriptView } from './components/Transcript/TranscriptView'
import { VideoStage } from './components/Preview/VideoStage'
import { formatDuration, formatTime } from './lib/format'
import { useEditor } from './store/useEditor'

export default function App() {
  const [projectId, setProjectId] = useState<string | null>(
    () => new URLSearchParams(location.search).get('project'),
  )
  const [exportOpen, setExportOpen] = useState(false)

  const project = useEditor((s) => s.project)
  const loadProject = useEditor((s) => s.loadProject)
  const loading = useEditor((s) => s.loading)
  const error = useEditor((s) => s.error)
  const editedDuration = useEditor((s) => s.editedDuration)
  const removed = useEditor((s) => s.removed)
  const past = useEditor((s) => s.past)
  const future = useEditor((s) => s.future)
  const undo = useEditor((s) => s.undo)
  const redo = useEditor((s) => s.redo)
  const resetEdits = useEditor((s) => s.resetEdits)

  useEffect(() => {
    if (projectId) void loadProject(projectId)
  }, [projectId, loadProject])

  const open = useCallback((id: string) => {
    setProjectId(id)
    // Keep the project in the URL so a refresh returns to the same edit.
    const url = new URL(location.href)
    url.searchParams.set('project', id)
    history.replaceState(null, '', url)
  }, [])

  const close = useCallback(() => {
    setProjectId(null)
    const url = new URL(location.href)
    url.searchParams.delete('project')
    history.replaceState(null, '', url)
  }, [])

  if (!projectId) return <StartScreen onOpen={open} />

  if (loading && !project) {
    return (
      <div className="flex h-full items-center justify-center">
        <div className="shimmer h-2 w-40 rounded-full" />
      </div>
    )
  }

  if (error) {
    return (
      <div className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center">
        <p className="text-sm text-ink-200">{error}</p>
        <button
          onClick={close}
          className="rounded-lg bg-ink-800 px-3 py-1.5 text-xs text-ink-200 transition hover:bg-ink-750"
        >
          Back to projects
        </button>
      </div>
    )
  }

  if (!project) return null

  const sourceDuration = project.media?.duration ?? 0
  const saved = Math.max(0, sourceDuration - editedDuration)
  const needsTranscript = project.transcript_status !== 'ready'

  return (
    <div className="flex h-full flex-col">
      {/* ---- top bar */}
      <header className="flex shrink-0 items-center gap-3 border-b border-ink-800 bg-ink-900 px-3 py-2.5">
        <button
          onClick={close}
          className="rounded-md p-1.5 text-ink-400 transition hover:bg-ink-800 hover:text-ink-100"
          title="Back to projects"
        >
          <ArrowLeft size={16} />
        </button>

        <div className="min-w-0">
          <h1 className="truncate text-sm font-medium text-ink-100">{project.name}</h1>
          {!needsTranscript && (
            <p className="text-[11px] tabular-nums text-ink-500">
              {formatTime(editedDuration)} of {formatTime(sourceDuration)}
              {saved > 0.05 && (
                <span className="text-accent-500"> · {formatDuration(saved)} removed</span>
              )}
            </p>
          )}
        </div>

        <div className="flex-1" />

        {!needsTranscript && (
          <>
            <div className="flex items-center gap-0.5">
              <button
                onClick={undo}
                disabled={past.length === 0}
                className="rounded-md p-1.5 text-ink-400 transition hover:bg-ink-800 hover:text-ink-100 disabled:cursor-not-allowed disabled:opacity-30"
                title="Undo (Ctrl+Z)"
              >
                <Undo2 size={15} />
              </button>
              <button
                onClick={redo}
                disabled={future.length === 0}
                className="rounded-md p-1.5 text-ink-400 transition hover:bg-ink-800 hover:text-ink-100 disabled:cursor-not-allowed disabled:opacity-30"
                title="Redo (Ctrl+Shift+Z)"
              >
                <Redo2 size={15} />
              </button>
              <button
                onClick={() => void resetEdits()}
                disabled={removed.size === 0}
                className="rounded-md p-1.5 text-ink-400 transition hover:bg-ink-800 hover:text-ink-100 disabled:cursor-not-allowed disabled:opacity-30"
                title="Restore everything"
              >
                <RotateCcw size={15} />
              </button>
            </div>

            <button
              onClick={() => setExportOpen(true)}
              className="flex items-center gap-1.5 rounded-lg bg-accent-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-accent-500"
            >
              <Download size={13} />
              Export
            </button>
          </>
        )}
      </header>

      {/* ---- workspace */}
      {needsTranscript ? (
        <TranscribeGate />
      ) : (
        <div className="flex min-h-0 flex-1">
          <section className="flex w-[42%] min-w-[360px] flex-col border-r border-ink-800">
            <VideoStage />
          </section>

          <section className="min-w-0 flex-1 bg-ink-950">
            <TranscriptHost />
          </section>

          <aside className="w-[300px] shrink-0 border-l border-ink-800 bg-ink-900">
            <Inspector />
          </aside>
        </div>
      )}

      <ExportDialog open={exportOpen} onOpenChange={setExportOpen} />
    </div>
  )
}

/**
 * Bridges the transcript's click-to-seek to the video element.
 *
 * The <video> lives inside VideoStage, so seeking is routed through a custom
 * event rather than lifting the ref up through the tree -- clicking a word must
 * move the playhead, and this keeps that one line of coupling explicit.
 */
function TranscriptHost() {
  const seek = useCallback((t: number) => {
    window.dispatchEvent(new CustomEvent('clearspeak:seek', { detail: t }))
  }, [])
  return <TranscriptView onSeek={seek} />
}
