"""Silence detection.

Long dead air is the other half of tightening a recording (fillers being the
first). The rule that keeps results listenable: pauses are SHORTENED, never
removed. Speech with every gap stripped sounds machine-gunned and is exhausting
to listen to -- the pause is part of the performance.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..models import SilenceGap, SilenceReport, Word


def detect_silences(
    words: Sequence[Word],
    threshold_s: float = 0.6,
    target_s: float = 0.25,
    *,
    duration: float | None = None,
    include_edges: bool = True,
) -> SilenceReport:
    """Find inter-word pauses longer than `threshold_s`.

    `savings` is what each gap would reclaim if shortened to `target_s`, so the
    UI can show a truthful "this saves 1:24" before the user commits.
    """
    gaps: list[SilenceGap] = []

    if include_edges and words and duration is not None:
        # Dead air before the first word is almost always unwanted.
        lead = words[0].start
        if lead > threshold_s:
            gaps.append(
                SilenceGap(
                    after_word_id=-1,  # sentinel: the gap precedes all speech
                    start=0.0,
                    end=words[0].start,
                    duration=lead,
                    savings=max(0.0, lead - target_s),
                )
            )

    for prev, nxt in zip(words, words[1:]):
        gap = nxt.start - prev.end
        if gap <= threshold_s:
            continue
        gaps.append(
            SilenceGap(
                after_word_id=prev.id,
                start=prev.end,
                end=nxt.start,
                duration=gap,
                savings=max(0.0, gap - target_s),
            )
        )

    if include_edges and words and duration is not None:
        trail = duration - words[-1].end
        if trail > threshold_s:
            gaps.append(
                SilenceGap(
                    after_word_id=words[-1].id,
                    start=words[-1].end,
                    end=duration,
                    duration=trail,
                    savings=max(0.0, trail - target_s),
                )
            )

    return SilenceReport(
        gaps=gaps,
        threshold=threshold_s,
        target=target_s,
        total_savings=sum(g.savings for g in gaps),
    )
