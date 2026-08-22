"""Paths, settings, and external binary resolution."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

# Repo root is three levels up from this file: clearspeak/ -> api/ -> apps/ -> root
REPO_ROOT = Path(__file__).resolve().parents[3]
WORKSPACE = Path(os.environ.get("CLEARSPEAK_WORKSPACE", REPO_ROOT / "workspace"))
PROJECTS_DIR = WORKSPACE / "projects"
MODELS_DIR = WORKSPACE / "models"


class BinaryNotFound(RuntimeError):
    """Raised when a required external binary cannot be located."""


def _probe_runs(path: str) -> bool:
    """A binary is only usable if it actually executes."""
    try:
        subprocess.run(
            [path, "-version"],
            capture_output=True,
            timeout=10,
            check=True,
        )
        return True
    except (OSError, subprocess.SubprocessError):
        return False


def _well_known(binary: str) -> list[Path]:
    """Standard Windows install locations for ffmpeg-family binaries.

    Checked because `winget install Gyan.FFmpeg` updates the machine PATH but not
    the PATH of an already-running shell. Without this, a fresh install appears to
    have done nothing until the user restarts their terminal -- and we would
    silently fall back to the older bundled build instead.
    """
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    candidates: list[Path] = []

    if local.name:
        winget = local / "Microsoft" / "WinGet"
        candidates.append(winget / "Links" / binary)
        pkgs = winget / "Packages"
        if pkgs.is_dir():
            # Gyan builds nest under a versioned directory, e.g. ffmpeg-9.0-full_build/bin
            candidates.extend(sorted(pkgs.glob(f"Gyan.FFmpeg*/*/bin/{binary}"), reverse=True))

    for root in (r"C:\ffmpeg\bin", r"C:\Program Files\ffmpeg\bin"):
        candidates.append(Path(root) / binary)

    return [c for c in candidates if c.exists()]


@lru_cache(maxsize=1)
def ffmpeg_path() -> str:
    """Locate ffmpeg: explicit env override, then PATH, then the imageio-ffmpeg wheel.

    The bundled wheel is a genuine fallback so a fresh clone works without a system
    install, but it ships ffmpeg *only* -- see ffprobe_path() for why that matters.
    """
    override = os.environ.get("CLEARSPEAK_FFMPEG")
    if override and _probe_runs(override):
        return override

    found = shutil.which("ffmpeg")
    if found and _probe_runs(found):
        return found

    for candidate in _well_known("ffmpeg.exe"):
        if _probe_runs(str(candidate)):
            return str(candidate)

    try:
        import imageio_ffmpeg

        bundled = imageio_ffmpeg.get_ffmpeg_exe()
        if _probe_runs(bundled):
            return bundled
    except Exception:  # noqa: BLE001 - fallback is best-effort by design
        pass

    raise BinaryNotFound(
        "ffmpeg not found. Install it with:  winget install Gyan.FFmpeg\n"
        "or point CLEARSPEAK_FFMPEG at an ffmpeg binary."
    )


@lru_cache(maxsize=1)
def ffprobe_path() -> str | None:
    """Locate ffprobe, or None if unavailable.

    imageio-ffmpeg does NOT bundle ffprobe, so this can legitimately be None on a
    machine with no system ffmpeg. Callers must fall back to parsing ffmpeg stderr
    rather than assuming ffprobe exists.
    """
    override = os.environ.get("CLEARSPEAK_FFPROBE")
    if override and _probe_runs(override):
        return override

    found = shutil.which("ffprobe")
    if found and _probe_runs(found):
        return found

    for candidate in _well_known("ffprobe.exe"):
        if _probe_runs(str(candidate)):
            return str(candidate)

    # ffprobe usually sits beside ffmpeg in the same bin directory.
    try:
        sibling = Path(ffmpeg_path()).with_name("ffprobe.exe")
        if sibling.exists() and _probe_runs(str(sibling)):
            return str(sibling)
    except BinaryNotFound:
        pass

    return None


@dataclass
class Settings:
    """Runtime configuration. Defaults are tuned for a 4-core CPU-only machine."""

    # ASR
    whisper_model: str = os.environ.get("CLEARSPEAK_WHISPER_MODEL", "small.en")
    whisper_compute_type: str = "int8"
    whisper_device: str = "cpu"

    # Cut quality. Whisper word timestamps drift 20-80ms; these tame the damage.
    cut_pad_s: float = 0.025          # widen kept ranges so consonants survive
    snap_window_s: float = 0.060      # search radius for a quieter cut point
    crossfade_s: float = 0.008        # audio crossfade at joins, kills clicks

    # Silence removal
    silence_threshold_s: float = 0.6  # gaps longer than this are candidates
    silence_target_s: float = 0.25    # ...shortened to this, never to zero

    # Export
    video_crf: int = 20
    video_preset: str = "veryfast"
    audio_bitrate: str = "192k"

    # Loudness target (broadcast/podcast standard)
    loudness_i: float = -16.0
    loudness_tp: float = -1.5
    loudness_lra: float = 11.0

    cors_origins: list[str] = field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
        ]
    )


settings = Settings()


def ensure_dirs() -> None:
    PROJECTS_DIR.mkdir(parents=True, exist_ok=True)
    MODELS_DIR.mkdir(parents=True, exist_ok=True)


def project_dir(project_id: str) -> Path:
    return PROJECTS_DIR / project_id
