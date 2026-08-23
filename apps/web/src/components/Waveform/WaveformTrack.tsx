import { useEffect, useRef } from 'react'
import { useEditor } from '../../store/useEditor'

/**
 * Canvas waveform with live cut-region dimming.
 *
 * Hand-rolled rather than WaveSurfer: the peaks already arrive pre-computed from
 * the server, and the cut overlay has to derive from the same EDL the player
 * uses. Wrapping a library around that would be more code than drawing it, and
 * it would introduce a second source of truth for what is cut.
 */
export function WaveformTrack({ onSeek }: { onSeek: (t: number) => void }) {
  const canvasRef = useRef<HTMLCanvasElement>(null)
  const wrapRef = useRef<HTMLDivElement>(null)

  const peaks = useEditor((s) => s.peaks)
  const cutRanges = useEditor((s) => s.cutRanges)
  const currentTime = useEditor((s) => s.currentTime)
  const project = useEditor((s) => s.project)

  const duration = project?.media?.duration ?? 0

  useEffect(() => {
    const canvas = canvasRef.current
    const wrap = wrapRef.current
    if (!canvas || !wrap || peaks.length === 0 || duration <= 0) return

    const draw = () => {
      const dpr = window.devicePixelRatio || 1
      const width = wrap.clientWidth
      const height = wrap.clientHeight
      if (width === 0 || height === 0) return

      canvas.width = width * dpr
      canvas.height = height * dpr
      canvas.style.width = `${width}px`
      canvas.style.height = `${height}px`

      const ctx = canvas.getContext('2d')
      if (!ctx) return
      ctx.scale(dpr, dpr)
      ctx.clearRect(0, 0, width, height)

      const mid = height / 2
      const barW = 2
      const gap = 1
      const step = barW + gap
      const bars = Math.floor(width / step)

      // Precompute which source-time each bar covers, so cut lookup is O(1).
      const cutLookup = new Uint8Array(bars)
      for (const cut of cutRanges) {
        const from = Math.floor((cut.start / duration) * bars)
        const to = Math.ceil((cut.end / duration) * bars)
        for (let i = Math.max(0, from); i < Math.min(bars, to); i++) cutLookup[i] = 1
      }

      const playheadBar = Math.floor((currentTime / duration) * bars)

      for (let i = 0; i < bars; i++) {
        // Map this bar onto the peaks array (peaks resolution != bar count).
        const peakIndex = Math.floor((i / bars) * peaks.length)
        const amplitude = peaks[peakIndex] ?? 0
        const barH = Math.max(2, amplitude * (height - 6))
        const x = i * step
        const y = mid - barH / 2

        if (cutLookup[i]) {
          ctx.fillStyle = 'rgba(74, 82, 101, 0.35)' // removed: dim and desaturated
        } else if (i <= playheadBar) {
          ctx.fillStyle = '#22c3d6' // played
        } else {
          ctx.fillStyle = '#4a5265' // upcoming
        }

        ctx.fillRect(x, y, barW, barH)
      }

      // Playhead
      if (currentTime > 0) {
        const x = (currentTime / duration) * width
        ctx.fillStyle = '#e5e8ef'
        ctx.fillRect(x - 0.5, 0, 1.5, height)
      }
    }

    draw()
    const observer = new ResizeObserver(draw)
    observer.observe(wrap)
    return () => observer.disconnect()
  }, [peaks, cutRanges, currentTime, duration])

  if (duration <= 0) return null

  return (
    <div className="border-t border-ink-800 bg-ink-900 px-4 py-2.5">
      <div
        ref={wrapRef}
        className="relative h-14 cursor-pointer"
        onPointerDown={(e) => {
          const rect = e.currentTarget.getBoundingClientRect()
          const seek = (clientX: number) => {
            const ratio = Math.max(0, Math.min(1, (clientX - rect.left) / rect.width))
            onSeek(ratio * duration)
          }
          seek(e.clientX)
          const onMove = (ev: PointerEvent) => seek(ev.clientX)
          const onUp = () => {
            window.removeEventListener('pointermove', onMove)
            window.removeEventListener('pointerup', onUp)
          }
          window.addEventListener('pointermove', onMove)
          window.addEventListener('pointerup', onUp)
        }}
      >
        {peaks.length === 0 ? (
          <div className="shimmer h-full w-full rounded" />
        ) : (
          <canvas ref={canvasRef} className="h-full w-full" />
        )}
      </div>
      <div className="mt-1 flex items-center gap-3 text-[10px] text-ink-500">
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-sm bg-accent-500" /> kept
        </span>
        <span className="flex items-center gap-1">
          <span className="h-2 w-2 rounded-sm bg-ink-500/40" /> removed
        </span>
      </div>
    </div>
  )
}
