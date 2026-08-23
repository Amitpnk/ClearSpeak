"""Tests for filler detection.

The load-bearing test in this file is `test_tier_b_is_never_auto_selected`: it
encodes the promise that ClearSpeak will not silently delete real words.
"""

from __future__ import annotations

from clearspeak.edit.fillers import (
    annotate_words,
    auto_selectable_word_ids,
    detect_fillers,
    normalize,
)
from clearspeak.models import FillerTier, Word


def mkwords(sentence: str) -> list[Word]:
    """One word per 0.5s, so timings are predictable."""
    return [
        Word(id=i, text=tok, start=i * 0.5, end=i * 0.5 + 0.4)
        for i, tok in enumerate(sentence.split())
    ]


def labels(report, tier: FillerTier) -> set[str]:
    return {g.label for g in report.groups if g.tier is tier}


# ---------------------------------------------------------------- normalize


def test_normalize_strips_punctuation_and_case():
    assert normalize("Um,") == "um"
    assert normalize("UH!") == "uh"
    assert normalize("don't") == "don't"


# ------------------------------------------------------------------- tier A


def test_detects_plain_disfluencies():
    report = detect_fillers(mkwords("So um I think uh this is important"))
    assert "um" in labels(report, FillerTier.A)
    assert "uh" in labels(report, FillerTier.A)


def test_tier_a_is_auto_selected():
    report = detect_fillers(mkwords("um yes uh no"))
    for group in report.groups:
        if group.tier is FillerTier.A:
            assert group.auto_select is True


def test_counts_repeated_fillers():
    report = detect_fillers(mkwords("um one um two um three"))
    um = next(g for g in report.groups if g.label == "um")
    assert um.count == 3


def test_punctuated_fillers_are_still_caught():
    words = [
        Word(id=0, text="Um,", start=0.0, end=0.4),
        Word(id=1, text="yes.", start=0.5, end=0.9),
    ]
    report = detect_fillers(words)
    assert "um" in labels(report, FillerTier.A)


# ------------------------------------------------------------------- tier B


def test_tier_b_is_never_auto_selected():
    """THE safety guarantee. Contextual words are surfaced, never auto-removed."""
    report = detect_fillers(mkwords("So like I mean this is you know important"))
    tier_b = [g for g in report.groups if g.tier is FillerTier.B]
    assert tier_b, "expected contextual candidates to be surfaced"
    for group in tier_b:
        assert group.auto_select is False, f"{group.label} must not be auto-selected"


def test_auto_selection_excludes_every_tier_b_word():
    words = mkwords("So like um you know this uh is important")
    report = detect_fillers(words)
    annotate_words(words, report)
    selectable = auto_selectable_word_ids(report)

    tier_b_ids = {
        wid
        for g in report.groups
        if g.tier is FillerTier.B
        for c in g.candidates
        for wid in c.word_ids
    }
    assert tier_b_ids, "test needs at least one tier B match"
    assert selectable.isdisjoint(tier_b_ids)


def test_multiword_phrases_are_detected_as_one_unit():
    words = mkwords("This is you know important")
    report = detect_fillers(words)
    yk = next((g for g in report.groups if g.label == "you know"), None)
    assert yk is not None
    assert len(yk.candidates[0].word_ids) == 2


def test_longer_phrase_wins_over_its_parts():
    """"you know" must not also register as a bare token match."""
    report = detect_fillers(mkwords("Well you know maybe"))
    assert "you know" in {g.label for g in report.groups}


# ------------------------------------------------- tier B context heuristics


def test_like_as_a_real_verb_is_not_flagged():
    report = detect_fillers(mkwords("I like this song"))
    assert "like" not in {g.label for g in report.groups}


def test_like_as_a_comparison_is_not_flagged():
    report = detect_fillers(mkwords("It looks like rain"))
    assert "like" not in {g.label for g in report.groups}


def test_like_as_filler_is_flagged():
    report = detect_fillers(mkwords("It was like really cold"))
    assert "like" in {g.label for g in report.groups}


def test_right_now_is_not_flagged():
    report = detect_fillers(mkwords("We should go right now"))
    assert "right" not in {g.label for g in report.groups}


def test_so_as_an_intensifier_is_not_flagged():
    report = detect_fillers(mkwords("That was so good"))
    assert "so" not in {g.label for g in report.groups}


# ------------------------------------------------------------------- tier C


def test_immediate_repetition_is_detected():
    words = [
        Word(id=0, text="the", start=0.0, end=0.2),
        Word(id=1, text="the", start=0.25, end=0.45),
        Word(id=2, text="cat", start=0.5, end=0.9),
    ]
    report = detect_fillers(words)
    rep = next((g for g in report.groups if g.tier is FillerTier.C), None)
    assert rep is not None
    # Only the FIRST of the pair is removed, so the word itself survives.
    assert rep.candidates[0].word_ids == [0]


def test_repetition_across_a_long_pause_is_left_alone():
    """A repeat after a pause reads as emphasis, not a stutter."""
    words = [
        Word(id=0, text="no", start=0.0, end=0.3),
        Word(id=1, text="no", start=2.0, end=2.3),
    ]
    report = detect_fillers(words)
    assert not [g for g in report.groups if g.tier is FillerTier.C]


# -------------------------------------------------------------- annotation


def test_annotate_marks_words_with_their_tier():
    words = mkwords("um hello")
    report = detect_fillers(words)
    annotate_words(words, report)
    assert words[0].filler_tier is FillerTier.A
    assert words[0].filler_label == "um"
    assert words[1].filler_tier is None


def test_candidates_carry_context_for_human_judgement():
    words = mkwords("this was like really quite cold outside today")
    report = detect_fillers(words)
    like = next(g for g in report.groups if g.label == "like")
    assert "[like]" in like.candidates[0].context


def test_clean_transcript_reports_nothing():
    report = detect_fillers(mkwords("The quick brown fox jumped"))
    assert report.total_count == 0
    assert report.groups == []
