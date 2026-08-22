"""Studio Sound: make a laptop-mic recording sound like it was recorded properly.

Two tiers, so the user chooses the quality/time trade:

  Tier 1  ffmpeg DSP chain      ~5s per audio-minute, always available
  Tier 2  + DeepFilterNet3      ~20s per audio-minute, needs the ML extras

The chain order matters and is not arbitrary:

  highpass    kill rumble first, so the compressor is not triggered by inaudible energy
  afftdn      spectral denoise while the noise floor is still stationary
  equalizer   cut boxy mud around 200Hz, lift presence around 3kHz
  deesser     tame the sibilance the presence lift just amplified
  acompressor even out level AFTER tonal shaping
  alimiter    catch transients so loudnorm has clean headroom
  loudnorm    land on -16 LUFS, the podcast/broadcast target

Denoise before EQ, EQ before compression, limiting before normalisation. Doing
compression before denoise would pump the noise floor audibly.
"""

from __future__ import annotations

import hashlib
import shutil
from collections.abc import Callable
from pathlib import Path

from ..config import settings
from ..media import ffmpeg
from ..models import StudioSoundSettings, StudioSoundStrength

ProgressFn = Callable[[float, str], None]


# Per-strength parameters. Subtle is genuinely subtle -- it should be safe to
# leave on for already-decent audio without making it sound processed.
_PRESETS: dict[StudioSoundStrength, dict[str, float]] = {
    StudioSoundStrength.SUBTLE: {
        "highpass": 70,
        "denoise_nr": 6,      # dB of noise reduction
        "mud_gain": -1.0,
        "presence_gain": 1.0,
        "deess": 0.25,
        "comp_ratio": 2.0,
        "comp_threshold": -20,
    },
    StudioSoundStrength.BALANCED: {
        "highpass": 80,
        "denoise_nr": 12,
        "mud_gain": -2.0,
        "presence_gain": 2.0,
        "deess": 0.4,
        "comp_ratio": 3.0,
        "comp_threshold": -18,
    },
    StudioSoundStrength.STRONG: {
        "highpass": 90,
        "denoise_nr": 20,
        "mud_gain": -3.5,
        "presence_gain": 3.5,
        "deess": 0.55,
        "comp_ratio": 4.0,
        "comp_threshold": -16,
    },
}


def build_filter_chain(strength: StudioSoundStrength) -> str:
    """Compose the ffmpeg audio filter chain for a strength preset."""
    p = _PRESETS[strength]
    return ",".join(
        [
            # 1. Remove rumble, handling noise, and HVAC before anything reacts to it.
            f"highpass=f={p['highpass']:.0f}",
            # 2. Adaptive spectral denoise. nt=w tracks a non-stationary noise floor.
            f"afftdn=nr={p['denoise_nr']:.0f}:nf=-25:tn=1",
            # 3. Tonal shaping: cut the boxiness, add intelligibility.
            f"equalizer=f=200:t=q:w=1.0:g={p['mud_gain']:.1f}",
            f"equalizer=f=3000:t=q:w=1.5:g={p['presence_gain']:.1f}",
            # 4. Tame the sibilance that the presence lift just emphasised.
            f"deesser=i={p['deess']:.2f}",
            # 5. Even out the performance now that the tone is settled.
            f"acompressor=threshold={p['comp_threshold']:.0f}dB:"
            f"ratio={p['comp_ratio']:.1f}:attack=5:release=100:makeup=1.5",
            # 6. Catch stray transients so normalisation has clean headroom.
            "alimiter=limit=-1dB:level=disabled",
            # 7. Land on the broadcast loudness target.
            f"loudnorm=I={settings.loudness_i}:TP={settings.loudness_tp}:"
            f"LRA={settings.loudness_lra}",
        ]
    )


def signature(cfg: StudioSoundSettings) -> str:
    """Fingerprint the settings so a cached render is invalidated when they change."""
    raw = f"{cfg.strength.value}|{cfg.ml_denoise}|{settings.loudness_i}"
    return hashlib.sha1(raw.encode()).hexdigest()[:12]


def ml_denoise_available() -> bool:
    """Whether Tier 2 is installed. Tier 1 works regardless."""
    try:
        import df  # noqa: F401  (DeepFilterNet package)

        return True
    except ImportError:
        return False


def _apply_ml_denoise(src: Path, dest: Path, on_progress: ProgressFn | None) -> Path:
    """Tier 2: DeepFilterNet3 speech/noise separation.

    Returns the denoised path, or the original if the model is unavailable --
    Studio Sound must never hard-fail just because the optional extra is missing.
    """
    if not ml_denoise_available():
        return src

    try:
        import torch
        from df.enhance import enhance, init_df, load_audio, save_audio

        if on_progress:
            on_progress(0.15, "loading DeepFilterNet")

        model, df_state, _ = init_df()

        if on_progress:
            on_progress(0.25, "ML denoise")

        audio, _ = load_audio(str(src), sr=df_state.sr())
        with torch.no_grad():
            enhanced = enhance(model, df_state, audio)
        save_audio(str(dest), enhanced, df_state.sr())

        return dest if dest.exists() else src
    except Exception:  # noqa: BLE001 - degrade to Tier 1 rather than fail the job
        return src


def render(
    src: Path,
    dest: Path,
    cfg: StudioSoundSettings,
    duration: float,
    on_progress: ProgressFn | None = None,
) -> Path:
    """Render enhanced audio for the whole track.

    Rendering the full track once (rather than per-clip) is what makes the A/B
    toggle in the UI instant: the player just swaps audio sources.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    work = src

    if cfg.ml_denoise:
        tmp = dest.with_name(f"{dest.stem}.df.wav")
        work = _apply_ml_denoise(src, tmp, on_progress)

    if on_progress:
        on_progress(0.35, "applying studio chain")

    chain = build_filter_chain(cfg.strength)

    ffmpeg.run_with_progress(
        [
            "-y", "-i", str(work),
            "-vn",
            "-af", chain,
            "-c:a", "aac", "-b:a", settings.audio_bitrate,
            "-movflags", "+faststart",
            str(dest),
        ],
        total_duration=duration,
        on_progress=(lambda p, m: on_progress(0.35 + p * 0.6, "studio sound")) if on_progress else None,
        label="studio sound",
    )

    # Clean up the intermediate ML render.
    if work is not src and work.exists():
        work.unlink(missing_ok=True)

    if on_progress:
        on_progress(1.0, "ready")
    return dest


def extract_plain_audio(src: Path, dest: Path, duration: float) -> Path:
    """The unprocessed A-side of the A/B comparison, in the same codec as the B-side.

    Matching codec and container matters: comparing a raw WAV against an AAC
    render would let container latency masquerade as a difference in the audio.
    """
    dest.parent.mkdir(parents=True, exist_ok=True)
    ffmpeg.run([
        "-y", "-i", str(src),
        "-vn",
        "-c:a", "aac", "-b:a", settings.audio_bitrate,
        "-movflags", "+faststart",
        str(dest),
    ])
    return dest
