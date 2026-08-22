"""Local transcription via faster-whisper (CTranslate2), CPU int8.

Tuned for a 4-core laptop with no CUDA:
  * int8 quantization -- roughly 4x faster than fp32 on CPU, negligible WER cost
  * Silero VAD -- skips silence entirely, a large win on real recordings
  * cpu_threads pinned to the physical core count

Expect ~1-2x realtime on `small.en`. Progress is reported per segment, because a
multi-minute silent wait is the worst failure mode available to this app.
"""

from __future__ import annotations

import os
from pathlib import Path

from ..config import MODELS_DIR, settings
from ..models import Segment, Word
from .base import ProgressFn, TranscriptionResult

_model_cache: dict[tuple[str, str], object] = {}


def _cpu_threads() -> int:
    """Physical cores, leaving one free so the UI stays responsive."""
    count = os.cpu_count() or 4
    return max(1, min(count - 1, 8)) if count > 2 else 1


class FasterWhisperProvider:
    name = "faster-whisper"

    def __init__(self, model_size: str | None = None) -> None:
        self.model_size = model_size or settings.whisper_model

    def _load_model(self):
        """Load (and cache) the model. First call downloads it -- once."""
        from faster_whisper import WhisperModel

        key = (self.model_size, settings.whisper_compute_type)
        if key not in _model_cache:
            MODELS_DIR.mkdir(parents=True, exist_ok=True)
            _model_cache[key] = WhisperModel(
                self.model_size,
                device=settings.whisper_device,
                compute_type=settings.whisper_compute_type,
                cpu_threads=_cpu_threads(),
                download_root=str(MODELS_DIR),
            )
        return _model_cache[key]

    def transcribe(
        self,
        audio_path: Path,
        duration: float,
        on_progress: ProgressFn | None = None,
    ) -> TranscriptionResult:
        def report(p: float, msg: str) -> None:
            if on_progress:
                on_progress(p, msg)

        report(0.02, f"loading {self.model_size}")
        model = self._load_model()

        report(0.06, "analysing audio")
        segments_iter, info = model.transcribe(
            str(audio_path),
            language="en" if self.model_size.endswith(".en") else None,
            word_timestamps=True,   # non-negotiable: the whole app needs word timings
            vad_filter=True,        # skip silence -- large speedup on real recordings
            vad_parameters={"min_silence_duration_ms": 500},
            beam_size=5,
            condition_on_previous_text=False,  # avoids runaway repetition loops
        )

        total = duration or getattr(info, "duration", 0.0) or 0.0

        words: list[Word] = []
        segments: list[Segment] = []
        word_id = 0

        # faster-whisper yields lazily; transcription happens as we iterate.
        for seg_index, seg in enumerate(segments_iter):
            seg_word_ids: list[int] = []

            for w in seg.words or []:
                text = (w.word or "").strip()
                if not text:
                    continue
                start = float(w.start)
                end = float(w.end)
                if end < start:
                    end = start
                words.append(
                    Word(
                        id=word_id,
                        text=text,
                        start=start,
                        end=end,
                        score=float(getattr(w, "probability", 1.0) or 1.0),
                    )
                )
                seg_word_ids.append(word_id)
                word_id += 1

            if seg_word_ids:
                segments.append(
                    Segment(
                        id=seg_index,
                        start=float(seg.start),
                        end=float(seg.end),
                        word_ids=seg_word_ids,
                    )
                )

            if total > 0:
                # Map audio position onto 0.08..0.98; the tail is post-processing.
                frac = min(1.0, float(seg.end) / total)
                report(0.08 + frac * 0.90, f"transcribing {_clock(seg.end)} / {_clock(total)}")

        _enforce_monotonic(words)

        report(0.99, f"{len(words)} words")
        return TranscriptionResult(
            words=words,
            segments=segments,
            language=getattr(info, "language", "en") or "en",
        )


def _enforce_monotonic(words: list[Word]) -> None:
    """Guarantee timestamps never travel backwards.

    Whisper occasionally emits a word starting fractionally before its
    predecessor ended. Left alone this produces overlapping kept-ranges and a
    stuttering preview, so we clamp here -- once, at the source.
    """
    for prev, cur in zip(words, words[1:]):
        if cur.start < prev.end:
            cur.start = prev.end
        if cur.end < cur.start:
            cur.end = cur.start


def _clock(seconds: float) -> str:
    m, s = divmod(int(seconds), 60)
    return f"{m}:{s:02d}"
