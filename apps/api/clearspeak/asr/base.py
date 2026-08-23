"""The transcription contract.

Everything downstream depends only on this interface, never on faster-whisper
directly. That is what makes swapping in a cloud engine (Deepgram, AssemblyAI)
a config change rather than a rewrite -- the local CPU engine is a choice, not a
structural commitment.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Protocol, runtime_checkable

from ..models import Segment, Word

# (progress 0..1, human-readable status)
ProgressFn = Callable[[float, str], None]


class TranscriptionResult:
    """Word-level transcript plus paragraph grouping for layout."""

    def __init__(self, words: list[Word], segments: list[Segment], language: str = "en") -> None:
        self.words = words
        self.segments = segments
        self.language = language


@runtime_checkable
class TranscriptionProvider(Protocol):
    """Any engine that turns audio into timed words."""

    name: str

    def transcribe(
        self,
        audio_path: Path,
        duration: float,
        on_progress: ProgressFn | None = None,
    ) -> TranscriptionResult:
        ...


def get_provider(name: str = "faster-whisper") -> TranscriptionProvider:
    """Resolve a provider by name.

    Cloud providers slot in here. v1 ships the local engine only, but the seam
    exists so adding one touches exactly this function.
    """
    if name in ("faster-whisper", "local", "whisper"):
        from .faster_whisper_provider import FasterWhisperProvider

        return FasterWhisperProvider()

    raise ValueError(
        f"Unknown transcription provider {name!r}. Available: faster-whisper"
    )
