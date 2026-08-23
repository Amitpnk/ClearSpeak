"""Thin, well-behaved wrapper around ffmpeg/ffprobe.

Two things here are load-bearing:

1. `run_filtergraph` writes the filter description to a FILE and passes
   -filter_complex_script. A heavily-cut export produces a filtergraph far larger
   than the ~32KB Windows command-line limit, so building the argv inline works
   in testing and then fails on real edits.

2. `probe` degrades gracefully when ffprobe is absent (imageio-ffmpeg ships
   ffmpeg only) by parsing ffmpeg's own stderr.
"""

from __future__ import annotations

import json
import re
import subprocess
import tempfile
from functools import lru_cache
from collections.abc import Callable, Sequence
from pathlib import Path

from ..config import ffmpeg_path, ffprobe_path
from ..models import MediaInfo

_DURATION_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+\.?\d*)")
_VIDEO_RE = re.compile(r"Stream #\d+:\d+.*?: Video: .*?(\d{2,5})x(\d{2,5})")
_AUDIO_RE = re.compile(r"Stream #\d+:\d+.*?: Audio:")
_FPS_RE = re.compile(r"(\d+\.?\d*)\s*fps")
_TIME_RE = re.compile(r"time=(\d+):(\d+):(\d+\.?\d*)")


class FFmpegError(RuntimeError):
    """ffmpeg exited non-zero.

    The exit code alone is useless (Windows reports it as a huge unsigned int), so
    the tail of stderr is folded into the message -- that is what actually reaches
    the user through the job's error field.
    """

    def __init__(self, message: str, stderr: str = "") -> None:
        detail = _last_error_line(stderr)
        super().__init__(f"{message}: {detail}" if detail else message)
        self.stderr = stderr


def _last_error_line(stderr: str) -> str:
    """Pull the most informative line out of ffmpeg's stderr."""
    lines = [ln.strip() for ln in stderr.strip().splitlines() if ln.strip()]
    if not lines:
        return ""
    for line in reversed(lines):
        low = line.lower()
        if any(k in low for k in ("error", "invalid", "unrecognized", "no such", "failed", "unable")):
            return line
    return lines[-1]


@lru_cache(maxsize=1)
def _ffmpeg_major_version() -> int:
    """Major version of the resolved ffmpeg, or 0 if it cannot be parsed."""
    try:
        out = subprocess.run(
            [ffmpeg_path(), "-version"], capture_output=True, text=True, timeout=15
        ).stdout
        m = re.search(r"ffmpeg version n?(\d+)", out)
        return int(m.group(1)) if m else 0
    except (OSError, subprocess.SubprocessError, ValueError):
        return 0


def filtergraph_file_args(path: str) -> list[str]:
    """Arguments that read a filtergraph from a file, for this ffmpeg version.

    Passing the graph via file rather than argv is what keeps a heavily-cut export
    from blowing past the ~32KB Windows command-line limit.

    The spelling changed: `-filter_complex_script` was deprecated in ffmpeg 7 and
    REMOVED in ffmpeg 9, replaced by the generic `-/opt file` form. Supporting
    both means the app works on whatever build the user happens to have.
    """
    if _ffmpeg_major_version() >= 7:
        return ["-/filter_complex", path]
    return ["-filter_complex_script", path]


def _tail(text: str, lines: int = 20) -> str:
    return "\n".join(text.strip().splitlines()[-lines:])


def run(args: Sequence[str], *, timeout: float | None = None) -> str:
    """Run ffmpeg with the given arguments; return stderr (where ffmpeg talks)."""
    cmd = [ffmpeg_path(), "-hide_banner", "-nostdin", *args]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if proc.returncode != 0:
        raise FFmpegError(
            f"ffmpeg failed (exit {proc.returncode})", _tail(proc.stderr)
        )
    return proc.stderr


def run_with_progress(
    args: Sequence[str],
    total_duration: float,
    on_progress: Callable[[float, str], None] | None = None,
    *,
    label: str = "processing",
) -> None:
    """Run ffmpeg, translating its `time=` output into 0..1 progress.

    Long encodes are the second-worst place in this app to show a dead spinner
    (transcription is the worst), so every encode reports real progress.
    """
    cmd = [ffmpeg_path(), "-hide_banner", "-nostdin", *args]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )

    collected: list[str] = []
    assert proc.stderr is not None
    for line in proc.stderr:
        collected.append(line)
        if on_progress and total_duration > 0:
            m = _TIME_RE.search(line)
            if m:
                h, mn, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
                elapsed = h * 3600 + mn * 60 + s
                on_progress(min(0.99, elapsed / total_duration), label)

    proc.wait()
    if proc.returncode != 0:
        raise FFmpegError(
            f"ffmpeg failed (exit {proc.returncode})", _tail("".join(collected))
        )


def run_filtergraph(
    input_args: Sequence[str],
    filtergraph: str,
    output_args: Sequence[str],
    *,
    total_duration: float = 0.0,
    on_progress: Callable[[float, str], None] | None = None,
    label: str = "rendering",
) -> None:
    """Run a complex filtergraph, passing it via file rather than argv.

    This is the guard against the Windows command-line length limit -- an export
    with a few hundred cuts generates a filtergraph well over 32KB.
    """
    with tempfile.NamedTemporaryFile(
        "w", suffix=".txt", delete=False, encoding="utf-8"
    ) as fh:
        fh.write(filtergraph)
        script_path = fh.name

    try:
        args = [*input_args, *filtergraph_file_args(script_path), *output_args]
        run_with_progress(args, total_duration, on_progress, label=label)
    finally:
        Path(script_path).unlink(missing_ok=True)


# ------------------------------------------------------------------- probing


def probe(path: Path) -> MediaInfo:
    """Inspect a media file, preferring ffprobe and falling back to ffmpeg stderr."""
    probe_bin = ffprobe_path()
    if probe_bin:
        try:
            return _probe_with_ffprobe(probe_bin, path)
        except (FFmpegError, subprocess.SubprocessError, json.JSONDecodeError, KeyError):
            pass  # fall through to the stderr parser
    return _probe_with_ffmpeg(path)


def _probe_with_ffprobe(probe_bin: str, path: Path) -> MediaInfo:
    cmd = [
        probe_bin, "-v", "quiet", "-print_format", "json",
        "-show_format", "-show_streams", str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if proc.returncode != 0:
        raise FFmpegError("ffprobe failed", _tail(proc.stderr))

    data = json.loads(proc.stdout)
    streams = data.get("streams", [])
    fmt = data.get("format", {})

    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    duration = float(fmt.get("duration") or 0.0)
    if duration <= 0:
        for s in streams:
            if s.get("duration"):
                duration = max(duration, float(s["duration"]))

    fps = None
    if video and video.get("avg_frame_rate"):
        num, _, den = video["avg_frame_rate"].partition("/")
        try:
            if den and float(den) != 0:
                fps = round(float(num) / float(den), 3)
        except ValueError:
            fps = None

    return MediaInfo(
        duration=duration,
        has_video=video is not None,
        has_audio=audio is not None,
        width=int(video["width"]) if video and video.get("width") else None,
        height=int(video["height"]) if video and video.get("height") else None,
        fps=fps,
        container=fmt.get("format_name"),
    )


def _probe_with_ffmpeg(path: Path) -> MediaInfo:
    """Parse ffmpeg's stderr. Used when ffprobe is not installed."""
    proc = subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-i", str(path)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    err = proc.stderr  # ffmpeg exits non-zero with no output file; that is expected

    duration = 0.0
    if m := _DURATION_RE.search(err):
        duration = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))

    width = height = None
    has_video = False
    if m := _VIDEO_RE.search(err):
        has_video = True
        width, height = int(m.group(1)), int(m.group(2))

    fps = float(m.group(1)) if (m := _FPS_RE.search(err)) else None

    return MediaInfo(
        duration=duration,
        has_video=has_video,
        has_audio=bool(_AUDIO_RE.search(err)),
        width=width,
        height=height,
        fps=fps,
        container=path.suffix.lstrip("."),
    )


# ---------------------------------------------------------------- extraction


def extract_audio(src: Path, dest: Path, *, sample_rate: int = 16000) -> None:
    """Extract mono PCM at the rate Whisper wants. Used for ASR only."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    run([
        "-y", "-i", str(src),
        "-vn",
        "-ac", "1",
        "-ar", str(sample_rate),
        "-c:a", "pcm_s16le",
        str(dest),
    ])


def measure_loudness(path: Path) -> dict[str, float]:
    """Measure integrated loudness with EBU R128. Used to verify Studio Sound."""
    stderr = subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-nostdin", "-i", str(path),
         "-af", "ebur128=peak=true", "-f", "null", "-"],
        capture_output=True, text=True, timeout=600,
    ).stderr

    out: dict[str, float] = {}
    for key, pattern in (
        ("integrated", r"I:\s*(-?\d+\.?\d*)\s*LUFS"),
        ("lra", r"LRA:\s*(-?\d+\.?\d*)\s*LU"),
        ("true_peak", r"Peak:\s*(-?\d+\.?\d*)\s*dBFS"),
    ):
        matches = re.findall(pattern, stderr)
        if matches:
            out[key] = float(matches[-1])  # the summary block is last
    return out
