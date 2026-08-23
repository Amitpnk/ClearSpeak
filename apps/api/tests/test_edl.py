"""Tests for the pure edit logic -- the part everything else derives from."""

from __future__ import annotations

import pytest

from clearspeak.edit.edl import (
    build_gap_overrides,
    compute_kept_ranges,
    edited_to_source,
    invert_ranges,
    merge_ranges,
    next_kept_time,
    snap_boundary,
    source_to_edited,
    total_duration,
)
from clearspeak.models import Edl, GapOverride, TimeRange, Word


def mkwords(spec: list[tuple[str, float, float]]) -> list[Word]:
    return [Word(id=i, text=t, start=s, end=e) for i, (t, s, e) in enumerate(spec)]


# Contiguous speech: five words, no gaps, 0.0 -> 5.0
@pytest.fixture
def words() -> list[Word]:
    return mkwords(
        [
            ("Hello", 0.0, 1.0),
            ("um", 1.0, 2.0),
            ("world", 2.0, 3.0),
            ("uh", 3.0, 4.0),
            ("today", 4.0, 5.0),
        ]
    )


# ------------------------------------------------------------------ merge


def test_merge_coalesces_touching_ranges():
    merged = merge_ranges([TimeRange(start=0, end=1), TimeRange(start=1, end=2)])
    assert len(merged) == 1
    assert merged[0].start == 0 and merged[0].end == 2


def test_merge_coalesces_overlapping_ranges():
    merged = merge_ranges([TimeRange(start=0, end=3), TimeRange(start=1, end=2)])
    assert len(merged) == 1
    assert merged[0].end == 3


def test_merge_keeps_disjoint_ranges_and_sorts():
    merged = merge_ranges([TimeRange(start=5, end=6), TimeRange(start=0, end=1)])
    assert [(r.start, r.end) for r in merged] == [(0, 1), (5, 6)]


def test_merge_drops_zero_length_ranges():
    assert merge_ranges([TimeRange(start=1, end=1)]) == []


# ------------------------------------------------------- compute_kept_ranges


def test_no_edits_keeps_everything(words):
    ranges = compute_kept_ranges(words, Edl(), duration=5.0, pad_s=0.0)
    assert len(ranges) == 1
    assert ranges[0].start == 0.0
    assert ranges[0].end == 5.0


def test_empty_transcript_keeps_whole_clip():
    ranges = compute_kept_ranges([], Edl(), duration=12.0)
    assert [(r.start, r.end) for r in ranges] == [(0.0, 12.0)]


def test_removing_a_word_drops_exactly_its_duration(words):
    """The headline guarantee: cutting one word shortens the timeline by its length."""
    before = total_duration(compute_kept_ranges(words, Edl(), 5.0, pad_s=0.0))
    edl = Edl(removed_word_ids={1})  # the "um", 1.0 -> 2.0
    after = total_duration(compute_kept_ranges(words, edl, 5.0, pad_s=0.0))
    assert before - after == pytest.approx(1.0)


def test_removing_a_word_splits_the_timeline(words):
    edl = Edl(removed_word_ids={1})
    ranges = compute_kept_ranges(words, edl, 5.0, pad_s=0.0)
    assert [(r.start, r.end) for r in ranges] == [(0.0, 1.0), (2.0, 5.0)]


def test_removing_all_words_yields_nothing(words):
    edl = Edl(removed_word_ids={0, 1, 2, 3, 4})
    assert compute_kept_ranges(words, edl, 5.0, pad_s=0.0) == []


def test_removing_adjacent_words_produces_one_gap(words):
    edl = Edl(removed_word_ids={1, 2})
    ranges = compute_kept_ranges(words, edl, 5.0, pad_s=0.0)
    assert [(r.start, r.end) for r in ranges] == [(0.0, 1.0), (3.0, 5.0)]


def test_removing_first_and_last(words):
    edl = Edl(removed_word_ids={0, 4})
    ranges = compute_kept_ranges(words, edl, 5.0, pad_s=0.0)
    assert [(r.start, r.end) for r in ranges] == [(1.0, 4.0)]


def test_padding_widens_but_is_clamped_to_media(words):
    ranges = compute_kept_ranges(words, Edl(), 5.0, pad_s=0.1)
    assert ranges[0].start == 0.0   # cannot pad before zero
    assert ranges[0].end == 5.0     # cannot pad past duration


# ------------------------------------------------------------------- gaps


def test_gap_override_shortens_a_pause():
    words = mkwords([("one", 0.0, 1.0), ("two", 4.0, 5.0)])  # 3s pause
    edl = Edl(gap_overrides=[GapOverride(after_word_id=0, target=0.25)])
    ranges = compute_kept_ranges(words, edl, 5.0, pad_s=0.0)
    # Pause shortened to 0.25s: 1.0s speech + 0.25 pause + 1.0s speech
    assert total_duration(ranges) == pytest.approx(2.25)


def test_untouched_gap_is_preserved():
    words = mkwords([("one", 0.0, 1.0), ("two", 4.0, 5.0)])
    ranges = compute_kept_ranges(words, Edl(), 5.0, pad_s=0.0)
    assert total_duration(ranges) == pytest.approx(5.0)


def test_build_gap_overrides_flags_only_long_pauses():
    words = mkwords([("a", 0.0, 1.0), ("b", 1.2, 2.0), ("c", 4.0, 5.0)])
    overrides = build_gap_overrides(words, threshold_s=0.6, target_s=0.25)
    assert [o.after_word_id for o in overrides] == [1]  # only the 2.0s gap


def test_pauses_are_shortened_never_removed():
    """Natural breathing room is what keeps edited speech listenable."""
    words = mkwords([("a", 0.0, 1.0), ("b", 9.0, 10.0)])
    overrides = build_gap_overrides(words, threshold_s=0.6, target_s=0.25)
    ranges = compute_kept_ranges(words, Edl(gap_overrides=overrides), 10.0, pad_s=0.0)
    assert total_duration(ranges) == pytest.approx(2.25)
    assert total_duration(ranges) > 2.0  # the pause survives, shortened


# ------------------------------------------------------------------ snapping


def test_snap_moves_boundary_to_the_quietest_point():
    # 10 buckets over 1s; the trough sits in bucket 5 (0.55s).
    peaks = [1.0, 1.0, 1.0, 1.0, 1.0, 0.0, 1.0, 1.0, 1.0, 1.0]
    snapped = snap_boundary(0.50, peaks, duration=1.0, window_s=0.15)
    assert snapped == pytest.approx(0.55)


def test_snap_is_a_noop_without_peaks():
    assert snap_boundary(0.5, None, 1.0, 0.1) == 0.5


def test_snap_stays_within_the_window():
    peaks = [0.0] + [1.0] * 9  # trough far away at bucket 0
    snapped = snap_boundary(0.9, peaks, duration=1.0, window_s=0.05)
    assert snapped == pytest.approx(0.9, abs=0.06)  # did not jump to the distant trough


# ------------------------------------------------------------------ mapping


def test_time_mapping_round_trips_across_a_cut(words):
    edl = Edl(removed_word_ids={1})
    ranges = compute_kept_ranges(words, edl, 5.0, pad_s=0.0)
    # 2.5s in the source sits in the second kept range, 0.5s past the cut.
    assert source_to_edited(ranges, 2.5) == pytest.approx(1.5)
    assert edited_to_source(ranges, 1.5) == pytest.approx(2.5)


def test_source_time_inside_a_cut_has_no_edited_position(words):
    edl = Edl(removed_word_ids={1})
    ranges = compute_kept_ranges(words, edl, 5.0, pad_s=0.0)
    assert source_to_edited(ranges, 1.5) is None  # inside the removed "um"


def test_next_kept_time_jumps_over_a_cut(words):
    edl = Edl(removed_word_ids={1})
    ranges = compute_kept_ranges(words, edl, 5.0, pad_s=0.0)
    assert next_kept_time(ranges, 1.5) == pytest.approx(2.0)   # skip forward
    assert next_kept_time(ranges, 0.5) == pytest.approx(0.5)   # already fine
    assert next_kept_time(ranges, 99.0) is None                # past the end


# ------------------------------------------------------------------ inverse


def test_invert_yields_the_cut_regions(words):
    edl = Edl(removed_word_ids={1})
    ranges = compute_kept_ranges(words, edl, 5.0, pad_s=0.0)
    cuts = invert_ranges(ranges, 5.0)
    assert [(r.start, r.end) for r in cuts] == [(1.0, 2.0)]


def test_invert_of_full_timeline_is_empty(words):
    ranges = compute_kept_ranges(words, Edl(), 5.0, pad_s=0.0)
    assert invert_ranges(ranges, 5.0) == []


def test_invert_of_nothing_is_everything():
    cuts = invert_ranges([], 5.0)
    assert [(r.start, r.end) for r in cuts] == [(0.0, 5.0)]
