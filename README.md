# ClearSpeak

Edit video by editing text.

ClearSpeak transcribes your recording, then lets you cut it by deleting words. Strike out a
sentence and the video cuts with it. One click strips every "um" and "uh". A Studio Sound pass
makes a laptop-mic recording sound like it was recorded properly.

Everything runs locally — your media never leaves the machine.

---

## Quick start

```powershell
.\scripts\setup.ps1     # venv, Python deps, ffmpeg, npm install
.\scripts\dev.ps1       # API on :8000, UI on http://localhost:5173
```

Then open <http://localhost:5173>, drop in a video, and hit **Start transcription**.

## Requirements

| | |
|---|---|
| Python | 3.11+ (the setup script resolves 3.12 explicitly; a system `python` of 3.8 is ignored) |
| Node | 20+ |
| ffmpeg | installed automatically via `winget install Gyan.FFmpeg` |
| GPU | not required — everything runs on CPU |

---

## How it works

The idea that makes the whole app tick: **the transcript is the timeline.**

Nothing ever modifies your media. The entire edit is three small pieces of state — the word list
from speech recognition, the set of words you removed, and any shortened pauses. One pure function,
`compute_kept_ranges()`, turns those into a list of surviving time ranges:

```
words + removed + gap overrides  ──►  kept ranges
                                          │
                      ┌───────────────────┼───────────────────┐
                      ▼                   ▼                   ▼
               player skips        waveform dims        export builds
               cut regions         cut regions          the filtergraph
```

Preview, waveform, and export are three renderings of the *same* list. That is why deleting a word
updates everything instantly, and why the exported file matches the preview exactly — there is no
second code path to drift out of sync.

Because speech-recognition timestamps drift by 20–80 ms, cutting exactly on a word boundary clips
consonants. Every cut edge is therefore snapped to the quietest point within ±60 ms, padded slightly,
and crossfaded — which is the difference between an edit that works and one that sounds professional.

## Filler words: why "like" is never removed automatically

The lexicon is tiered by how safe removal actually is.

| Tier | Examples | Behaviour |
|---|---|---|
| **A** — filler sounds | `um` `uh` `er` `mm` | Never real words. Auto-selected. |
| **C** — repetitions | `the the`, `I I` | Stutters. Auto-selected; only the first of the pair goes. |
| **B** — sometimes filler | `like` `so` `actually` `you know` `right` | **Detected, highlighted, never auto-removed.** |

Tier B is the point of the design. "Like" and "so" are real words far more often than they are
filler, and silently deleting them rewrites what the speaker said. ClearSpeak surfaces them with
counts and surrounding context and lets a human decide. Context heuristics also keep genuine usages
out of the list entirely — *"I like this"*, *"looks like rain"*, and *"right now"* are never flagged.

Pauses follow the same principle: long silences are **shortened, never removed**. Speech with every
gap stripped out sounds rushed and is tiring to listen to.

## Studio Sound

Two tiers, so you pick the quality/time trade:

- **Tier 1 — DSP chain** (~5 s per audio-minute, always available)
  `highpass → afftdn denoise → EQ (cut mud, lift presence) → de-ess → compress → limit → loudnorm`
  Ordered deliberately: denoise before EQ, EQ before compression, limiting before normalisation.
  Compressing before denoising would audibly pump the noise floor.
- **Tier 2 — DeepFilterNet3** (~20 s per audio-minute, optional install)
  ML speech/noise separation for genuinely noisy or roomy sources.

Both master to **−16 LUFS** with −1.5 dBTP headroom, the podcast/broadcast target. Enhanced audio is
rendered once for the whole track, so the A/B toggle in the player is instant.

```powershell
# Optional Tier 2 (large, ~2GB — pulls CPU torch)
apps\api\.venv\Scripts\pip install -r apps\api\requirements-ml.txt
```

---

## Performance on CPU

Transcription is the slow step, and it is honest about it — real progress and an ETA, not a spinner.

| Step | Roughly |
|---|---|
| Transcription (`small.en`) | ~0.5–2× realtime |
| Studio Sound, Tier 1 | ~5 s per audio-minute |
| Export | ~0.5–1× realtime |

If transcription is too slow, drop to a smaller model:

```powershell
$env:CLEARSPEAK_WHISPER_MODEL = "base.en"
```

Transcription sits behind a provider interface (`apps/api/clearspeak/asr/base.py`), so swapping in a
cloud engine is a config change rather than a rewrite.

---

## Layout

```
apps/
  api/clearspeak/
    edit/edl.py          the pure timeline logic — start here
    edit/fillers.py      tiered lexicon + context heuristics
    asr/                 transcription provider interface
    audio/               Studio Sound
    media/               ffmpeg wrapper, peaks, export
  web/src/
    lib/edl.ts           client mirror of edl.py, for instant feedback
    components/          Preview · Waveform · Transcript · Inspector · Export
workspace/               your projects and media (gitignored)
```

## Keyboard

| | |
|---|---|
| `Space` | play / pause |
| `←` `→` | seek 3 s (`Shift` for 10 s) |
| click a word | seek there |
| drag / `Shift`-click | select a range |
| `Delete` | cut the selection |
| double-click | remove or restore one word |
| `Ctrl+Z` / `Ctrl+Shift+Z` | undo / redo |
| `Ctrl+A` | select all |
| `Esc` | clear selection |

## Tests

```powershell
apps\api\.venv\Scripts\python -m pytest apps\api\tests -q
cd apps\web; npm run typecheck
```

The suite concentrates on the logic that everything else derives from: kept-range computation across
adjacent, overlapping, and total-removal cases; boundary snapping; time mapping in both directions;
and the filler tiering — including an explicit test that Tier B words are never auto-selected.

## Not in this version

Speaker diarization · burned-in captions · multi-track timeline · overdub · desktop packaging ·
cloud transcription backends (the interface ships; the implementations do not).
