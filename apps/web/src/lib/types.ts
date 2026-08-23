// Mirrors apps/api/clearspeak/models.py. Kept in sync by hand -- the surface is
// small and stable enough that a codegen step would cost more than it saves.

export type FillerTier = 'a' | 'b' | 'c'

export interface Word {
  id: number
  text: string
  start: number
  end: number
  score: number
  filler_tier: FillerTier | null
  filler_label: string | null
}

export interface Segment {
  id: number
  start: number
  end: number
  word_ids: number[]
  speaker: string | null
}

export interface TimeRange {
  start: number
  end: number
}

export interface GapOverride {
  after_word_id: number
  target: number
}

export type StudioStrength = 'subtle' | 'balanced' | 'strong'

export interface StudioSoundSettings {
  enabled: boolean
  strength: StudioStrength
  ml_denoise: boolean
  rendered_path: string | null
  rendered_signature: string | null
}

export interface Edl {
  removed_word_ids: number[]
  gap_overrides: GapOverride[]
  studio_sound: StudioSoundSettings
}

export interface MediaInfo {
  duration: number
  has_video: boolean
  has_audio: boolean
  width: number | null
  height: number | null
  fps: number | null
  container: string | null
}

export type TranscriptStatus = 'none' | 'running' | 'ready' | 'failed'

export interface Project {
  id: string
  name: string
  created_at: number
  source_filename: string
  media: MediaInfo | null
  words: Word[]
  segments: Segment[]
  edl: Edl
  transcript_status: TranscriptStatus
  transcript_error: string | null
}

export interface ProjectSummary {
  id: string
  name: string
  created_at: number
  duration: number | null
  transcript_status: TranscriptStatus
}

export interface FillerCandidate {
  word_ids: number[]
  label: string
  tier: FillerTier
  start: number
  end: number
  context: string
}

export interface FillerGroup {
  label: string
  tier: FillerTier
  count: number
  total_duration: number
  auto_select: boolean
  candidates: FillerCandidate[]
}

export interface FillerReport {
  groups: FillerGroup[]
  total_count: number
  total_duration: number
}

export interface SilenceGap {
  after_word_id: number
  start: number
  end: number
  duration: number
  savings: number
}

export interface SilenceReport {
  gaps: SilenceGap[]
  threshold: number
  target: number
  total_savings: number
}

export type JobState = 'pending' | 'running' | 'done' | 'failed'

export interface JobView {
  id: string
  kind: string
  state: JobState
  progress: number
  message: string
  result: Record<string, unknown> | null
  error: string | null
  eta_s: number | null
}

export interface Timeline {
  kept: TimeRange[]
  cuts: TimeRange[]
  source_duration: number
  edited_duration: number
}

export interface ExportEstimate {
  source_duration: number
  edited_duration: number
  removed_duration: number
  segments: number
  removed_words: number
  has_video: boolean
}

export type ExportFormat = 'mp4' | 'mp3' | 'wav' | 'srt' | 'vtt'

export interface Health {
  status: string
  version: string
  ffmpeg: string | null
  ffprobe: string | null
  whisper_model: string
  projects: number
  error?: string
}
