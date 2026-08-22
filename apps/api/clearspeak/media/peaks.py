"""Waveform envelope extraction.

Peaks are computed server-side and shipped as JSON so the browser never has to
download and decode a multi-hundred-megabyte media file just to draw a waveform.

The same envelope does double duty: it draws the waveform AND it is what
`edit.edl.snap_boundary` searches to find a quiet place to cut.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

import numpy as np

from ..config import ffmpeg_path

# Resolution of the envelope. ~600 buckets per minute is plenty for a waveform
# and gives boundary snapping ~100ms granularity to work with.
BUCKETS_PER_MINUTE = 600
MIN_BUCKETS = 400
MAX_BUCKETS = 24000

# Downmixed rate for envelope extraction. Low, because we only need amplitude.
ENVELOPE_SAMPLE_RATE = 8000


def extract_peaks(src: Path, duration: float) -> list[float]:
    """Return a normalized 0..1 amplitude envelope for the whole file.

    Streams raw mono PCM out of ffmpeg and reduces it to per-bucket RMS. RMS
    rather than absolute peak because it tracks perceived loudness better, which
    is what makes snap_boundary land in genuine silence rather than between two
    samples of a loud waveform.
    """
    if duration <= 0:
        return []

    bucket_count = int(duration / 60.0 * BUCKETS_PER_MINUTE)
    bucket_count = max(MIN_BUCKETS, min(MAX_BUCKETS, bucket_count))

    cmd = [
        ffmpeg_path(), "-hide_banner", "-nostdin", "-v", "error",
        "-i", str(src),
        "-vn",
        "-ac", "1",
        "-ar", str(ENVELOPE_SAMPLE_RATE),
        "-f", "s16le",
        "-c:a", "pcm_s16le",
        "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, timeout=1800)
    if proc.returncode != 0 or not proc.stdout:
        return []

    samples = np.frombuffer(proc.stdout, dtype=np.int16).astype(np.float32) / 32768.0
    if samples.size == 0:
        return []

    # Reshape into buckets, padding the tail so the split is even.
    per_bucket = max(1, samples.size // bucket_count)
    usable = per_bucket * bucket_count
    if usable > samples.size:
        samples = np.pad(samples, (0, usable - samples.size))
    trimmed = samples[:usable].reshape(bucket_count, per_bucket)

    rms = np.sqrt(np.mean(np.square(trimmed), axis=1))

    peak = float(rms.max())
    if peak > 0:
        rms = rms / peak  # normalize so the waveform always fills its box

    return [round(float(v), 4) for v in rms]
