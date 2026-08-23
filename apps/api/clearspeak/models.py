"""Core data model.

The transcript IS the timeline. A project holds an immutable word list from ASR
plus a small mutable edit state (`Edl`); everything the user sees -- preview,
waveform, export -- is derived from those two by `edit.edl.compute_kept_ranges`.
Media is never mutated.
"""

from __future__ import annotations

from enum import Enum

from pydantic import BaseModel, Field


class FillerTier(str, Enum):
    """How confident we are that a token is disposable.

    A is safe to auto-select. B is *not* -- those words are frequently real, and
    silently deleting them corrupts the speaker's meaning. C is repair-type
    disfluency (stutters, immediate repeats).
    """

    A = "a"  # pure disfluency: um, uh, er
    B = "b"  # contextual: like, so, actually -- flagged, never auto-removed
    C = "c"  # repairs: immediate repetitions


class Word(BaseModel):
    """One ASR token with its timing. Immutable once transcribed."""

    id: int
    text: str
    start: float
    end: float
    score: float = 1.0
    # Populated by filler detection; None means "ordinary word".
    filler_tier: FillerTier | None = None
    filler_label: str | None = None  # the lexicon entry matched, e.g. "you know"

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class Segment(BaseModel):
    """A paragraph-ish grouping of words, used only for transcript layout."""

    id: int
    start: float
    end: float
    word_ids: list[int]
    speaker: str | None = None


class TimeRange(BaseModel):
    start: float
    end: float

    @property
    def duration(self) -> float:
        return max(0.0, self.end - self.start)


class GapOverride(BaseModel):
    """A silence between two words, shortened to `target` seconds."""

    after_word_id: int
    target: float


class StudioSoundStrength(str, Enum):
    SUBTLE = "subtle"
    BALANCED = "balanced"
    STRONG = "strong"


class StudioSoundSettings(BaseModel):
    enabled: bool = False
    strength: StudioSoundStrength = StudioSoundStrength.BALANCED
    ml_denoise: bool = False  # Tier 2 DeepFilterNet3; slower, needs the ML extras
    # Set once a render completes, so the UI knows the A/B source is ready.
    rendered_path: str | None = None
    rendered_signature: str | None = None  # invalidates when settings change


class Edl(BaseModel):
    """The entire mutable edit state. Small, serializable, undo-friendly."""

    removed_word_ids: set[int] = Field(default_factory=set)
    gap_overrides: list[GapOverride] = Field(default_factory=list)
    studio_sound: StudioSoundSettings = Field(default_factory=StudioSoundSettings)


class MediaInfo(BaseModel):
    duration: float
    has_video: bool
    has_audio: bool
    width: int | None = None
    height: int | None = None
    fps: float | None = None
    container: str | None = None


class TranscriptStatus(str, Enum):
    NONE = "none"
    RUNNING = "running"
    READY = "ready"
    FAILED = "failed"


class Project(BaseModel):
    id: str
    name: str
    created_at: float
    source_filename: str
    media: MediaInfo | None = None
    words: list[Word] = Field(default_factory=list)
    segments: list[Segment] = Field(default_factory=list)
    edl: Edl = Field(default_factory=Edl)
    transcript_status: TranscriptStatus = TranscriptStatus.NONE
    transcript_error: str | None = None


# ---------------------------------------------------------------- API payloads


class ProjectSummary(BaseModel):
    id: str
    name: str
    created_at: float
    duration: float | None = None
    transcript_status: TranscriptStatus


class EdlPatch(BaseModel):
    """Partial EDL update. Absent fields are left untouched."""

    removed_word_ids: list[int] | None = None
    gap_overrides: list[GapOverride] | None = None


class FillerCandidate(BaseModel):
    """One matched filler occurrence, ready for the Inspector panel."""

    word_ids: list[int]  # multi-word for phrases like "you know"
    label: str
    tier: FillerTier
    start: float
    end: float
    context: str  # surrounding text, so the user can judge Tier B in situ


class FillerGroup(BaseModel):
    """All occurrences of one lexicon entry, e.g. every `um`."""

    label: str
    tier: FillerTier
    count: int
    total_duration: float
    auto_select: bool  # true only for Tier A
    candidates: list[FillerCandidate]


class FillerReport(BaseModel):
    groups: list[FillerGroup]
    total_count: int
    total_duration: float


class SilenceGap(BaseModel):
    after_word_id: int
    start: float
    end: float
    duration: float
    savings: float  # seconds reclaimed if shortened to the target


class SilenceReport(BaseModel):
    gaps: list[SilenceGap]
    threshold: float
    target: float
    total_savings: float


class ExportFormat(str, Enum):
    MP4 = "mp4"
    MP3 = "mp3"
    WAV = "wav"
    SRT = "srt"
    VTT = "vtt"


class ExportRequest(BaseModel):
    format: ExportFormat = ExportFormat.MP4
    apply_studio_sound: bool = True


class JobState(str, Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    FAILED = "failed"


class JobView(BaseModel):
    id: str
    kind: str
    state: JobState
    progress: float = 0.0
    message: str = ""
    result: dict | None = None
    error: str | None = None
    eta_s: float | None = None


Timeline = list[TimeRange]
