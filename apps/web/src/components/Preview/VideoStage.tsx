import { Pause, Play, SkipBack, SkipForward, Volume2, VolumeX, Wand2 } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'
import { api } from '../../lib/api'
import { formatTime } from '../../lib/format'
import { useEditor } from '../../store/useEditor'
import { WaveformTrack } from '../Waveform/WaveformTrack'
import { useEdlPlayback } from './useEdlPlayback'

export function VideoStage() {
  const videoRef = useRef<HTMLVideoElement>(null)
  const audioRef = useRef<HTMLAudioElement>(null)

  const project = useEditor((s) => s.project)
  const currentTime = useEditor((s) => s.currentTime)
  const playing = useEditor((s) => s.playing)
  const editedDuration = useEditor((s) => s.editedDuration)
  const studioEnabled = useEditor((s) => s.studioEnabled)
  const setStudioEnabled = useEditor((s) => s.setStudioEnabled)

  const { toggle, seekEdited, editedTime, seekSource } = useEdlPlayback(videoRef, audioRef)
  const [muted, setMuted] = useState(false)
  const [scrubbing, setScrubbing] = useState<number | null>(null)

  const studioReady = Boolean(project?.edl.studio_sound.rendered_path)
  const hasVideo = project?.media?.has_video ?? false

  // The video element is muted whenever enhanced audio is driving playback,
  // so the two tracks never sound at once.
  useEffect(() => {
    const video = videoRef.current
    if (!video) return
    video.muted = muted || (studioEnabled && studioReady)
    const audio = audioRef.current
    if (audio) audio.muted = muted
  }, [muted, studioEnabled, studioReady])

  // Clicking a word in the transcript seeks the video. Routed as an event so the
  // transcript never needs a ref into the player.
  useEffect(() => {
    const onSeek = (e: Event) => seekSource((e as CustomEvent<number>).detail)
    window.addEventListener('clearspeak:seek', onSeek)
    return () => window.removeEventListener('clearspeak:seek', onSeek)
  }, [seekSource])

  // Keyboard transport. Skipped while typing so it cannot hijack a text field.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement
      if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA' || el.isContentEditable) return

      if (e.code === 'Space') {
        e.preventDefault()
        toggle()
      } else if (e.code === 'ArrowLeft' && !e.metaKey && !e.ctrlKey) {
        e.preventDefault()
        seekEdited(Math.max(0, editedTime(currentTime) - (e.shiftKey ? 10 : 3)))
      } else if (e.code === 'ArrowRight' && !e.metaKey && !e.ctrlKey) {
        e.preventDefault()
        seekEdited(Math.min(editedDuration, editedTime(currentTime) + (e.shiftKey ? 10 : 3)))
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggle, seekEdited, editedTime, currentTime, editedDuration])

  if (!project) return null

  const position = scrubbing ?? editedTime(currentTime)
  const pct = editedDuration > 0 ? (position / editedDuration) * 100 : 0

  return (
    <div className="flex h-full flex-col">
      {/* ---- stage */}
      <div className="relative flex min-h-0 flex-1 items-center justify-center bg-ink-950 p-3">
        <div className="relative flex h-full w-full items-center justify-center overflow-hidden rounded-xl bg-black ring-1 ring-ink-800">
          <video
            ref={videoRef}
            src={api.mediaUrl(project.id, 'source')}
            className="max-h-full max-w-full"
            playsInline
            preload="auto"
            onClick={toggle}
            onLoadedMetadata={(e) => {
              // Nudge to the first surviving frame so the stage shows a poster
              // rather than a black rectangle before the user hits play.
              const el = e.currentTarget
              if (el.currentTime === 0) {
                const first = useEditor.getState().keptRanges[0]
                el.currentTime = first ? first.start + 0.05 : 0.05
              }
            }}
            onEnded={() => useEditor.getState().setPlaying(false)}
          />

          {/* Enhanced audio rides alongside the video, which is what makes the
              A/B toggle instant instead of a re-render. */}
          {studioReady && (
            <audio ref={audioRef} src={api.mediaUrl(project.id, 'enhanced')} preload="auto" />
          )}

          {!hasVideo && (
            <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 text-ink-400">
              <div className="flex h-16 w-16 items-center justify-center rounded-full bg-ink-850">
                <Volume2 size={26} />
              </div>
              <p className="text-sm">Audio only</p>
            </div>
          )}

          {!playing && (
            <button
              onClick={toggle}
              className="absolute inset-0 flex items-center justify-center bg-black/20 transition hover:bg-black/30"
              aria-label="Play"
            >
              <span className="flex h-16 w-16 items-center justify-center rounded-full bg-black/60 backdrop-blur ring-1 ring-white/15">
                <Play size={26} className="ml-1 text-white" fill="currentColor" />
              </span>
            </button>
          )}

          {studioEnabled && studioReady && (
            <div className="pointer-events-none absolute right-3 top-3 flex items-center gap-1.5 rounded-full bg-accent-600/90 px-2.5 py-1 text-[11px] font-semibold text-white shadow-lg">
              <Wand2 size={12} />
              Studio Sound
            </div>
          )}
        </div>
      </div>

      {/* ---- transport */}
      <div className="flex flex-col gap-2 border-t border-ink-800 bg-ink-900 px-4 py-3">
        {/* Scrubber runs on the EDITED timeline, so its length reflects the cut. */}
        <div
          className="group relative h-6 cursor-pointer"
          onPointerDown={(e) => {
            const rect = e.currentTarget.getBoundingClientRect()
            const move = (clientX: number) => {
              const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width))
              setScrubbing(ratio * editedDuration)
            }
            move(e.clientX)
            const onMove = (ev: PointerEvent) => move(ev.clientX)
            const onUp = (ev: PointerEvent) => {
              const ratio = Math.max(0, Math.min(1, (ev.clientX - rect.left) / rect.width))
              seekEdited(ratio * editedDuration)
              setScrubbing(null)
              window.removeEventListener('pointermove', onMove)
              window.removeEventListener('pointerup', onUp)
            }
            window.addEventListener('pointermove', onMove)
            window.addEventListener('pointerup', onUp)
          }}
        >
          <div className="absolute top-1/2 h-1 w-full -translate-y-1/2 rounded-full bg-ink-700">
            <div
              className="h-full rounded-full bg-accent-500 transition-[width] duration-75"
              style={{ width: `${pct}%` }}
            />
          </div>
          <div
            className="absolute top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 rounded-full bg-white opacity-0 shadow transition group-hover:opacity-100"
            style={{ left: `${pct}%` }}
          />
        </div>

        <div className="flex items-center gap-3">
          <button
            onClick={() => seekEdited(Math.max(0, editedTime(currentTime) - 5))}
            className="rounded-md p-1.5 text-ink-300 transition hover:bg-ink-800 hover:text-ink-100"
            title="Back 5s"
          >
            <SkipBack size={16} />
          </button>

          <button
            onClick={toggle}
            className="flex h-9 w-9 items-center justify-center rounded-full bg-ink-100 text-ink-950 transition hover:bg-white"
            title={playing ? 'Pause (Space)' : 'Play (Space)'}
          >
            {playing ? <Pause size={16} fill="currentColor" /> : <Play size={16} className="ml-0.5" fill="currentColor" />}
          </button>

          <button
            onClick={() => seekEdited(Math.min(editedDuration, editedTime(currentTime) + 5))}
            className="rounded-md p-1.5 text-ink-300 transition hover:bg-ink-800 hover:text-ink-100"
            title="Forward 5s"
          >
            <SkipForward size={16} />
          </button>

          <div className="ml-1 font-mono text-xs tabular-nums text-ink-300">
            <span className="text-ink-100">{formatTime(position)}</span>
            <span className="mx-1 text-ink-600">/</span>
            <span>{formatTime(editedDuration)}</span>
          </div>

          <div className="flex-1" />

          {studioReady && (
            <button
              onClick={() => setStudioEnabled(!studioEnabled)}
              className={[
                'flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-xs font-medium transition',
                studioEnabled
                  ? 'bg-accent-600 text-white hover:bg-accent-500'
                  : 'bg-ink-800 text-ink-300 hover:bg-ink-750 hover:text-ink-100',
              ].join(' ')}
              title="Compare original and enhanced audio"
            >
              <Wand2 size={13} />
              {studioEnabled ? 'Enhanced' : 'Original'}
            </button>
          )}

          <button
            onClick={() => setMuted(!muted)}
            className="rounded-md p-1.5 text-ink-300 transition hover:bg-ink-800 hover:text-ink-100"
            title={muted ? 'Unmute' : 'Mute'}
          >
            {muted ? <VolumeX size={16} /> : <Volume2 size={16} />}
          </button>
        </div>
      </div>

      <WaveformTrack onSeek={seekSource} />
    </div>
  )
}
