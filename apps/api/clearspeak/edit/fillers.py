"""Filler-word detection.

The product is named for this feature, so it is deliberately not a find-and-replace.

The lexicon is tiered by how safe removal is:

  Tier A  pure disfluency (um, uh, er)      -- safe to auto-select
  Tier B  contextual (like, so, actually)   -- flagged, NEVER auto-selected
  Tier C  repairs (immediate repetitions)   -- safe to auto-select

Tier B is the whole point of the design. "Like", "so", and "right" are real words
far more often than they are filler; auto-deleting them silently corrupts what the
speaker said. We surface them with counts and context and let a human decide.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from ..models import FillerCandidate, FillerGroup, FillerReport, FillerTier, Word

# ---------------------------------------------------------------------- lexicon

# Unambiguous disfluencies. These are never meaningful English words.
TIER_A: tuple[tuple[str, ...], ...] = (
    ("um",), ("umm",), ("ummm",),
    ("uh",), ("uhh",), ("uhhh",),
    ("er",), ("err",), ("erm",),
    ("ah",), ("ahh",),
    ("mm",), ("mmm",), ("hmm",), ("hmmm",),
    ("eh",),
)

# Real words that are *sometimes* filler. Order matters: longer phrases are
# matched first so "you know" wins over a bare "know".
TIER_B: tuple[tuple[str, ...], ...] = (
    ("you", "know"),
    ("i", "mean"),
    ("sort", "of"),
    ("kind", "of"),
    ("or", "something"),
    ("or", "whatever"),
    ("like",),
    ("actually",),
    ("basically",),
    ("literally",),
    ("obviously",),
    ("honestly",),
    ("right",),
    ("so",),
    ("well",),
    ("okay",),
)

_ALL_PHRASES: tuple[tuple[tuple[str, ...], FillerTier], ...] = tuple(
    [(p, FillerTier.A) for p in TIER_A] + [(p, FillerTier.B) for p in TIER_B]
)

# Sorted longest-first so multi-word phrases match before their constituents.
_SORTED_PHRASES = tuple(sorted(_ALL_PHRASES, key=lambda x: -len(x[0])))

_PUNCT_RE = re.compile(r"[^\w']+", re.UNICODE)
_SENTENCE_END_RE = re.compile(r"[.!?]\s*$")


def normalize(text: str) -> str:
    """Strip punctuation and case so lexicon matching is stable."""
    return _PUNCT_RE.sub("", text.lower()).strip()


# ------------------------------------------------------------------ heuristics

# If "like" follows one of these, it is a real verb or preposition, not filler.
# "I like it", "things like this", "looks like rain", "feels like home".
_LIKE_REAL_PREDECESSORS = frozenset(
    {
        "i", "you", "we", "they", "he", "she", "it", "who", "people",
        "look", "looks", "looked", "looking",
        "feel", "feels", "felt", "feeling",
        "sound", "sounds", "sounded",
        "seem", "seems", "seemed",
        "taste", "tastes", "smell", "smells",
        "act", "acts", "acted", "acting",
        "just", "much", "more", "something", "anything", "nothing",
        "would", "really", "dont", "don't", "doesnt", "doesn't", "didnt", "didn't",
    }
)

# "so" is a real intensifier/conjunction after these, or before an adjective.
_SO_REAL_PREDECESSORS = frozenset({"and", "or", "but", "not", "is", "was", "am", "are"})

# "right" is real in these constructions: "right now", "turn right", "the right one".
_RIGHT_REAL_SUCCESSORS = frozenset(
    {"now", "here", "there", "away", "after", "before", "hand", "side", "answer", "one", "thing"}
)
_RIGHT_REAL_PREDECESSORS = frozenset({"the", "a", "turn", "turned", "all", "that's", "thats", "be"})

# "well" is real as an adverb/adjective: "done well", "well done", "as well".
_WELL_REAL_PREDECESSORS = frozenset({"as", "very", "pretty", "done", "did", "works", "worked", "go", "goes", "went"})

# "actually"/"literally"/"honestly" are usually filler but real when they modify a
# verb directly; we keep them Tier B regardless, so no extra heuristic is needed.


def _is_sentence_initial(words: Sequence[Word], idx: int) -> bool:
    """True when this word opens a sentence (start of transcript, or after . ! ?)."""
    if idx == 0:
        return True
    return bool(_SENTENCE_END_RE.search(words[idx - 1].text))


def _prev_norm(words: Sequence[Word], idx: int) -> str:
    return normalize(words[idx - 1].text) if idx > 0 else ""


def _next_norm(words: Sequence[Word], idx: int, span: int) -> str:
    nxt = idx + span
    return normalize(words[nxt].text) if nxt < len(words) else ""


def _is_filler_in_context(
    phrase: tuple[str, ...],
    words: Sequence[Word],
    idx: int,
) -> bool:
    """Decide whether a Tier B match is genuinely filler at this position.

    Conservative by design: when unsure, return True so it is *surfaced* to the
    user (still unselected), rather than hidden. Being flagged costs nothing;
    being silently deleted costs the sentence.
    """
    head = phrase[0]
    prev = _prev_norm(words, idx)
    nxt = _next_norm(words, idx, len(phrase))

    if head == "like":
        # "I like", "looks like", "things like this" -> real word.
        return prev not in _LIKE_REAL_PREDECESSORS

    if head == "so":
        # Filler when it opens a clause; real as "so big" / "and so".
        if prev in _SO_REAL_PREDECESSORS:
            return False
        # "so <adjective/adverb>" is an intensifier. Approximate: if the next word
        # is short and not a pronoun, it is likely an intensifier.
        if nxt in {"much", "many", "far", "long", "good", "bad", "big", "small", "hard", "easy"}:
            return False
        return _is_sentence_initial(words, idx) or prev == ""

    if head == "right":
        if nxt in _RIGHT_REAL_SUCCESSORS or prev in _RIGHT_REAL_PREDECESSORS:
            return False
        return True

    if head == "well":
        if prev in _WELL_REAL_PREDECESSORS:
            return False
        return _is_sentence_initial(words, idx)

    if head == "okay":
        return _is_sentence_initial(words, idx)

    return True


# -------------------------------------------------------------------- matching


def _match_phrase_at(words: Sequence[Word], idx: int, phrase: tuple[str, ...]) -> bool:
    if idx + len(phrase) > len(words):
        return False
    return all(normalize(words[idx + k].text) == token for k, token in enumerate(phrase))


def _detect_repetitions(words: Sequence[Word], claimed: set[int]) -> list[FillerCandidate]:
    """Tier C: an immediately repeated word ("the the", "I I").

    Only the FIRST of the pair is marked for removal -- deleting both would drop
    the word entirely. Repeats separated by a long pause are treated as deliberate
    emphasis and left alone.
    """
    out: list[FillerCandidate] = []
    for i in range(len(words) - 1):
        if i in claimed or (i + 1) in claimed:
            continue
        a, b = words[i], words[i + 1]
        na, nb = normalize(a.text), normalize(b.text)
        if not na or na != nb:
            continue
        # A long pause between them suggests intent, not a stutter.
        if b.start - a.end > 0.5:
            continue
        out.append(
            FillerCandidate(
                word_ids=[a.id],
                label=f"{na} {nb}",
                tier=FillerTier.C,
                start=a.start,
                end=a.end,
                context=_context(words, i, 1),
            )
        )
    return out


def _context(words: Sequence[Word], idx: int, span: int, radius: int = 5) -> str:
    """A short window of surrounding text, so Tier B can be judged in situ."""
    lo = max(0, idx - radius)
    hi = min(len(words), idx + span + radius)
    parts = []
    for i in range(lo, hi):
        text = words[i].text.strip()
        if lo <= i < idx or idx + span <= i < hi:
            parts.append(text)
        else:
            parts.append(f"[{text}]")
    return " ".join(parts)


def detect_fillers(words: Sequence[Word]) -> FillerReport:
    """Scan the transcript and group every filler candidate by lexicon entry."""
    candidates: list[FillerCandidate] = []
    claimed: set[int] = set()  # word *indices* already consumed by a longer phrase

    for idx in range(len(words)):
        if idx in claimed:
            continue
        for phrase, tier in _SORTED_PHRASES:
            if not _match_phrase_at(words, idx, phrase):
                continue
            if tier is FillerTier.B and not _is_filler_in_context(phrase, words, idx):
                continue

            span = len(phrase)
            span_words = [words[idx + k] for k in range(span)]
            candidates.append(
                FillerCandidate(
                    word_ids=[w.id for w in span_words],
                    label=" ".join(phrase),
                    tier=tier,
                    start=span_words[0].start,
                    end=span_words[-1].end,
                    context=_context(words, idx, span),
                )
            )
            claimed.update(range(idx, idx + span))
            break

    candidates.extend(_detect_repetitions(words, claimed))

    # ---- group by label
    by_label: dict[str, list[FillerCandidate]] = {}
    for c in candidates:
        by_label.setdefault(c.label, []).append(c)

    groups: list[FillerGroup] = []
    for label, items in by_label.items():
        tier = items[0].tier
        groups.append(
            FillerGroup(
                label=label,
                tier=tier,
                count=len(items),
                total_duration=sum(c.end - c.start for c in items),
                # THE safety guarantee: only unambiguous tiers are pre-selected.
                auto_select=tier in (FillerTier.A, FillerTier.C),
                candidates=sorted(items, key=lambda c: c.start),
            )
        )

    # Tier A first, then C, then B; most frequent first within a tier.
    tier_rank = {FillerTier.A: 0, FillerTier.C: 1, FillerTier.B: 2}
    groups.sort(key=lambda g: (tier_rank[g.tier], -g.count))

    return FillerReport(
        groups=groups,
        total_count=len(candidates),
        total_duration=sum(c.end - c.start for c in candidates),
    )


def annotate_words(words: list[Word], report: FillerReport) -> None:
    """Stamp filler metadata onto the word list so the transcript can style it."""
    by_id: dict[int, Word] = {w.id: w for w in words}
    for group in report.groups:
        for cand in group.candidates:
            for wid in cand.word_ids:
                w = by_id.get(wid)
                if w is not None:
                    w.filler_tier = cand.tier
                    w.filler_label = cand.label


def auto_selectable_word_ids(report: FillerReport) -> set[int]:
    """Word ids a one-click "remove fillers" action may safely take.

    Tier B is excluded here by construction -- that exclusion is the contract the
    test suite asserts.
    """
    out: set[int] = set()
    for group in report.groups:
        if not group.auto_select:
            continue
        for cand in group.candidates:
            out.update(cand.word_ids)
    return out
