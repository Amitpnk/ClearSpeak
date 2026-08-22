import { useCallback, useEffect, useRef } from 'react'
import { editedToSource, nextKeptTime, sourceToEdited } from '../../lib/edl'
import { useEditor } from '../../store/useEditor'

/**
 * Makes a plain <video> element play an edited timeline.
 *
 * The media file is never modified, so playback has to skip removed regions in
 * real time. Two things make that feel seamless rather than glitchy:
 *
 *  1. `requestVideoFrameCallback` (falling back to rAF) instead of `timeupdate`.
 *     `timeupdate` fires only ~4x/second, which means up to 250ms of removed
 *     audio leaks through on every cut -- clearly audible.
 *
 *  2. The audio element for Studio Sound is slaved to the video's clock and
 *     re-synced only when it drifts past a threshold. Correcting every frame
 *     produces a stutter; never correcting lets the tracks separate.
 */
export function useEdlPlayback(
  videoRef: React.RefObject<HTMLVideoElement | null>,
  audioRef: React.RefObject<HTMLAudioElement | null>,
) {
  const keptRanges = useEditor((s) => s.keptRanges)
  const setCurrentTime = useEditor((s) => s.setCurrentTime)
  const setPlaying = useEditor((s) => s.setPlaying)
  const studioEnabled = useEditor((s) => s.studioEnabled)

  const rangesRef = useRef(keptRanges)
  rangesRef.current = keptRanges

  // Drift beyond this and we hard-resync the enhanced audio track.
  const SYNC_TOLERANCE = 0.12

  useEffect(() => {
    const video = videoRef.current
    if (!video) return

    let handle = 0
    let cancelled = false

    const tick = () => {
      if (cancelled) return
      const ranges = rangesRef.current
      const t = video.currentTime

      if (ranges.length > 0) {
        const target = nextKeptTime(ranges, t)

        if (target === null) {
          // Past the final kept range: the edited video has ended.
          video.pause()
          const last = ranges[ranges.length - 1]
          video.currentTime = last.end
          setPlaying(false)
        } else if (target > t + 0.001) {
          // Inside a cut -- jump to the next surviving moment.
          video.currentTime = target
          const audio = audioRef.current
          if (audio) audio.currentTime = target
        }
      }

      setCurrentTime(video.currentTime)

      // Keep the enhanced audio locked to the video clock.
      const audio = audioRef.current
      if (audio && studioEnabled && !audio.paused) {
        if (Math.abs(audio.currentTime - video.currentTime) > SYNC_TOLERANCE) {
          audio.currentTime = video.currentTime
        }
      }

      schedule()
    }

    const schedule = () => {
      if (cancelled) return
      if ('requestVideoFrameCallback' in video) {
        handle = (video as any).requestVideoFrameCallback(tick)
      } else {
        handle = requestAnimationFrame(tick)
      }
    }

    schedule()
    return () => {
      cancelled = true
      if ('cancelVideoFrameCallback' in video) {
        try {
          ;(video as any).cancelVideoFrameCallback(handle)
        } catch {
          /* element already torn down */
        }
      } else {
        cancelAnimationFrame(handle)
      }
    }
  }, [videoRef, audioRef, setCurrentTime, setPlaying, studioEnabled])

  /** Seek to a source-media timestamp, snapping out of cuts. */
  const seekSource = useCallback(
    (t: number) => {
      const video = videoRef.current
      if (!video) return
      const ranges = rangesRef.current
      const target = ranges.length ? (nextKeptTime(ranges, t) ?? t) : t
      video.currentTime = target
      const audio = audioRef.current
      if (audio) audio.currentTime = target
      setCurrentTime(target)
    },
    [videoRef, audioRef, setCurrentTime],
  )

  /** Seek by position on the EDITED timeline -- what the transport bar uses. */
  const seekEdited = useCallback(
    (t: number) => {
      const source = editedToSource(rangesRef.current, t)
      if (source !== null) seekSource(source)
    },
    [seekSource],
  )

  const play = useCallback(async () => {
    const video = videoRef.current
    if (!video) return

    // If playback finished, restart from the first kept moment.
    const ranges = rangesRef.current
    if (ranges.length && nextKeptTime(ranges, video.currentTime) === null) {
      seekSource(ranges[0].start)
    }

    try {
      const audio = audioRef.current
      if (audio && studioEnabled) {
        audio.currentTime = video.currentTime
        await Promise.all([video.play(), audio.play()])
      } else {
        await video.play()
      }
      setPlaying(true)
    } catch {
      setPlaying(false) // autoplay policy or a torn-down element
    }
  }, [videoRef, audioRef, studioEnabled, setPlaying, seekSource])

  const pause = useCallback(() => {
    videoRef.current?.pause()
    audioRef.current?.pause()
    setPlaying(false)
  }, [videoRef, audioRef, setPlaying])

  const toggle = useCallback(() => {
    const video = videoRef.current
    if (!video) return
    if (video.paused) void play()
    else pause()
  }, [videoRef, play, pause])

  /** Current position on the edited timeline, for display. */
  const editedTime = useCallback(
    (sourceTime: number) => sourceToEdited(rangesRef.current, sourceTime) ?? 0,
    [],
  )

  return { seekSource, seekEdited, play, pause, toggle, editedTime }
}
