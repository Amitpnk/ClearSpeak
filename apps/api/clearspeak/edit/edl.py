"""The single source of truth for what survives an edit.

Preview playback, the waveform overlay, and the export filtergraph are three
renderings of ONE list produced here. Keeping that list in one pure function is
what stops the preview and the exported file from drifting apart.

Everything in this module is pure: no I/O, no ffmpeg, no globals. That is
deliberate -- it makes the trickiest logic in the app cheap to unit-test.
"""

from __future__ import annotations

from collections.abc import Sequence

from ..models import Edl, GapOverride, TimeRange, Word

# Ranges closer together than this are treated as touching and merged. Below a
# millisecond the distinction is meaningless to both ffmpeg and the ear.
_EPSILON = 1e-3


def merge_ranges(ranges: Sequence[TimeRange], epsilon: float = _EPSILON) -> list[TimeRange]:
    """Sort, drop empties, and coalesce overlapping or adjacent ranges."""
    usable = [r for r in ranges if r.duration > epsilon]
    if not usable:
        return []

    usable.sort(key=lambda r: r.start)
    merged = [TimeRange(start=usable[0].start, end=usable[0].end)]

    for cur in usable[1:]:
        last = merged[-1]
        if cur.start <= last.end + epsilon:
            # Overlapping or touching -- extend rather than append.
            if cur.end > last.end:
                last.end = cur.end
        else:
            merged.append(TimeRange(start=cur.start, end=cur.end))

    return merged


def snap_boundary(
    t: float,
    peaks: Sequence[float] | None,
    duration: float,
    window_s: float,
) -> float:
    """Nudge a cut point toward the quietest nearby moment.

    Whisper word timestamps drift by 20-80ms. Cutting exactly on them clips
    plosives and leaves audible stubs. `peaks` is the same envelope the waveform
    already uses, so this costs nothing extra: we scan +/- window_s and cut where
    the signal is weakest.

    Falls back to the original timestamp when no envelope is available.
    """
    if not peaks or duration <= 0 or window_s <= 0:
        return t

    per_bucket = duration / len(peaks)
    if per_bucket <= 0:
        return t

    lo = max(0, int((t - window_s) / per_bucket))
    hi = min(len(peaks) - 1, int((t + window_s) / per_bucket))
    if hi <= lo:
        return t

    best_idx = lo
    best_val = peaks[lo]
    for i in range(lo, hi + 1):
        if peaks[i] < best_val:
            best_val, best_idx = peaks[i], i

    snapped = (best_idx + 0.5) * per_bucket
    return max(0.0, min(duration, snapped))


def compute_kept_ranges(
    words: Sequence[Word],
    edl: Edl,
    duration: float,
    peaks: Sequence[float] | None = None,
    pad_s: float = 0.025,
    snap_window_s: float = 0.060,
) -> list[TimeRange]:
    """Derive the surviving timeline from the word list plus the edit state.

    This is *the* function. Deleting a word, stripping fillers, and shortening a
    pause are all expressed as changes to `edl`; the resulting timeline always
    comes from here.

    Returns ranges in source-media time, sorted and non-overlapping.
    """
    if not words:
        # No transcript yet: the whole clip is intact.
        return [TimeRange(start=0.0, end=duration)] if duration > 0 else []

    removed = edl.removed_word_ids
    gap_targets = {g.after_word_id: g.target for g in edl.gap_overrides}

    kept: list[TimeRange] = []
    prev_kept: Word | None = None
    prev_index: int | None = None

    for idx, word in enumerate(words):
        if word.id in removed:
            continue

        start = word.start
        end = word.end

        # Were these two survivors neighbours in the source, or is there deleted
        # material between them? This distinction is the whole ballgame: a pause
        # between neighbours is speech rhythm and must be preserved, while a hole
        # left by a deleted word is a cut and must NOT be bridged.
        was_adjacent = prev_index is not None and prev_index == idx - 1

        if prev_kept is None:
            # Keep a little runway before the first word so it does not start abruptly.
            start = max(0.0, start - pad_s)
        elif was_adjacent:
            gap = start - prev_kept.end
            target = gap_targets.get(prev_kept.id)
            if target is not None and gap > target:
                # Shortened pause: keep only `target` seconds of the silence.
                start = max(prev_kept.end, start - target)
            elif gap > 0:
                # Untouched pause between neighbours -- keep it whole so the
                # cadence of natural speech survives the edit.
                start = prev_kept.end
        else:
            # A genuine cut edge. Pad outward so the first consonant is not clipped.
            start = max(0.0, start - pad_s)

        end = min(duration, end + pad_s) if duration > 0 else end + pad_s

        if peaks and not was_adjacent:
            # Only snap true cut edges; interior joins are not cuts.
            start = snap_boundary(start, peaks, duration, snap_window_s)

        kept.append(TimeRange(start=start, end=end))
        prev_kept = word
        prev_index = idx

    merged = merge_ranges(kept)

    # Snap the trailing edge of each surviving range so joins land in quiet.
    if peaks:
        for r in merged:
            r.end = snap_boundary(r.end, peaks, duration, snap_window_s)
        merged = merge_ranges(merged)

    return merged


def total_duration(ranges: Sequence[TimeRange]) -> float:
    return sum(r.duration for r in ranges)


def source_to_edited(ranges: Sequence[TimeRange], t: float) -> float | None:
    """Map a source-media timestamp onto the edited timeline.

    Returns None when `t` falls inside a removed region (nothing to map to).
    Used for retiming subtitles against the exported file.
    """
    elapsed = 0.0
    for r in ranges:
        if t < r.start:
            return None
        if t <= r.end:
            return elapsed + (t - r.start)
        elapsed += r.duration
    return None


def edited_to_source(ranges: Sequence[TimeRange], t: float) -> float | None:
    """Inverse of `source_to_edited`: edited-timeline time -> source time.

    This is what the preview player uses to know where to seek in the original
    file, and what makes scrubbing an edited timeline feel native.
    """
    elapsed = 0.0
    for r in ranges:
        if t <= elapsed + r.duration:
            return r.start + (t - elapsed)
        elapsed += r.duration
    return ranges[-1].end if ranges else None


def next_kept_time(ranges: Sequence[TimeRange], t: float) -> float | None:
    """Given a source time inside a cut, find where playback should resume.

    Returns None if `t` is past the final kept range (playback has ended).
    The preview player calls this on every timeupdate to jump over cuts.
    """
    for r in ranges:
        if t < r.start:
            return r.start
        if t <= r.end:
            return t  # already inside kept material
    return None


def invert_ranges(ranges: Sequence[TimeRange], duration: float) -> list[TimeRange]:
    """The complement: everything cut. Drives the dimmed regions on the waveform."""
    if duration <= 0:
        return []
    if not ranges:
        return [TimeRange(start=0.0, end=duration)]

    gaps: list[TimeRange] = []
    cursor = 0.0
    for r in ranges:
        if r.start > cursor + _EPSILON:
            gaps.append(TimeRange(start=cursor, end=r.start))
        cursor = max(cursor, r.end)
    if cursor < duration - _EPSILON:
        gaps.append(TimeRange(start=cursor, end=duration))
    return gaps


def build_gap_overrides(
    words: Sequence[Word],
    threshold_s: float,
    target_s: float,
) -> list[GapOverride]:
    """Build overrides for every inter-word pause longer than `threshold_s`.

    Pauses are shortened, never eliminated -- natural breathing room is what keeps
    edited speech listenable rather than machine-gun paced.
    """
    overrides: list[GapOverride] = []
    for prev, nxt in zip(words, words[1:]):
        if nxt.start - prev.end > threshold_s:
            overrides.append(GapOverride(after_word_id=prev.id, target=target_s))
    return overrides
