"""Turn an EDL into a real file.

Arbitrary cut points make stream-copy impossible (cuts would snap to keyframes and
drift), so export re-encodes. The filtergraph is trim/atrim per kept range followed
by a single concat.

The critical detail: the graph is written to a FILE and passed via
-filter_complex_script. A video with a few hundred cuts produces a graph well past
the ~32KB Windows command-line limit, which is a failure that only shows up on
real edits, never in a quick test.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from pathlib import Path

from ..config import settings
from ..models import ExportFormat, TimeRange, Word
from ..edit.edl import source_to_edited
from . import ffmpeg

ProgressFn = Callable[[float, str], None]

# Concat has a practical limit on inputs before ffmpeg gets unhappy with memory.
# Beyond this we render in batches and concat the batches.
MAX_SEGMENTS_PER_PASS = 300


def build_filtergraph(ranges: Sequence[TimeRange], with_video: bool) -> str:
    """Compose trim/atrim + concat for the kept ranges.

    setpts/asetpts reset each segment to a zero base, which is what lets concat
    splice them without gaps or freezes.
    """
    lines: list[str] = []
    labels: list[str] = []

    for i, r in enumerate(ranges):
        start = f"{r.start:.4f}"
        end = f"{r.end:.4f}"
        if with_video:
            lines.append(
                f"[0:v]trim=start={start}:end={end},setpts=PTS-STARTPTS[v{i}]"
            )
            labels.append(f"[v{i}]")
        lines.append(
            f"[0:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS[a{i}]"
        )
        labels.append(f"[a{i}]")

    n = len(ranges)
    if with_video:
        # Interleave [v0][a0][v1][a1]... as concat expects.
        pairs = "".join(f"[v{i}][a{i}]" for i in range(n))
        lines.append(f"{pairs}concat=n={n}:v=1:a=1[outv][outa]")
    else:
        chain = "".join(f"[a{i}]" for i in range(n))
        lines.append(f"{chain}concat=n={n}:v=0:a=1[outa]")

    return ";\n".join(lines)


def export_media(
    source: Path,
    dest: Path,
    ranges: Sequence[TimeRange],
    *,
    fmt: ExportFormat,
    has_video: bool,
    audio_override: Path | None = None,
    on_progress: ProgressFn | None = None,
) -> Path:
    """Render the edited timeline.

    `audio_override` lets a Studio Sound render supply the audio while video comes
    from the original file -- the enhanced track is a full-length rendering of the
    same timeline, so identical trim points apply to both.
    """
    if not ranges:
        raise ValueError("Nothing to export -- every word has been removed.")

    dest.parent.mkdir(parents=True, exist_ok=True)
    want_video = has_video and fmt is ExportFormat.MP4
    kept_duration = sum(r.duration for r in ranges)

    if len(ranges) > MAX_SEGMENTS_PER_PASS:
        return _export_batched(
            source, dest, ranges,
            fmt=fmt, want_video=want_video,
            audio_override=audio_override, on_progress=on_progress,
        )

    input_args: list[str] = []
    if audio_override is not None and audio_override.exists():
        # Video from input 0, audio from input 1, both trimmed identically.
        input_args = ["-y", "-i", str(source), "-i", str(audio_override)]
        graph = _build_dual_input_graph(ranges, want_video)
    else:
        input_args = ["-y", "-i", str(source)]
        graph = build_filtergraph(ranges, want_video)

    output_args = _output_args(fmt, want_video)

    ffmpeg.run_filtergraph(
        input_args,
        graph,
        output_args + [str(dest)],
        total_duration=kept_duration,
        on_progress=on_progress,
        label="exporting",
    )
    return dest


def _build_dual_input_graph(ranges: Sequence[TimeRange], with_video: bool) -> str:
    """Same as build_filtergraph, but audio is pulled from a second input."""
    lines: list[str] = []
    for i, r in enumerate(ranges):
        start, end = f"{r.start:.4f}", f"{r.end:.4f}"
        if with_video:
            lines.append(f"[0:v]trim=start={start}:end={end},setpts=PTS-STARTPTS[v{i}]")
        lines.append(f"[1:a]atrim=start={start}:end={end},asetpts=PTS-STARTPTS[a{i}]")

    n = len(ranges)
    if with_video:
        pairs = "".join(f"[v{i}][a{i}]" for i in range(n))
        lines.append(f"{pairs}concat=n={n}:v=1:a=1[outv][outa]")
    else:
        chain = "".join(f"[a{i}]" for i in range(n))
        lines.append(f"{chain}concat=n={n}:v=0:a=1[outa]")
    return ";\n".join(lines)


def _output_args(fmt: ExportFormat, want_video: bool) -> list[str]:
    if fmt is ExportFormat.MP4 and want_video:
        return [
            "-map", "[outv]", "-map", "[outa]",
            "-c:v", "libx264", "-crf", str(settings.video_crf),
            "-preset", settings.video_preset, "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-b:a", settings.audio_bitrate,
            "-movflags", "+faststart",
        ]
    if fmt is ExportFormat.WAV:
        return ["-map", "[outa]", "-c:a", "pcm_s16le"]
    if fmt is ExportFormat.MP3:
        return ["-map", "[outa]", "-c:a", "libmp3lame", "-b:a", settings.audio_bitrate]
    # Audio-only fallback (e.g. MP4 requested for an audio-only source).
    return ["-map", "[outa]", "-c:a", "aac", "-b:a", settings.audio_bitrate]


def _export_batched(
    source: Path,
    dest: Path,
    ranges: Sequence[TimeRange],
    *,
    fmt: ExportFormat,
    want_video: bool,
    audio_override: Path | None,
    on_progress: ProgressFn | None,
) -> Path:
    """Render in batches, then concat the batches.

    Very heavily-cut projects (hundreds of segments) exhaust ffmpeg's patience in
    one pass; batching keeps each graph manageable.
    """
    import tempfile

    tmpdir = Path(tempfile.mkdtemp(prefix="clearspeak-export-"))
    parts: list[Path] = []
    batches = [
        ranges[i : i + MAX_SEGMENTS_PER_PASS]
        for i in range(0, len(ranges), MAX_SEGMENTS_PER_PASS)
    ]

    try:
        for bi, batch in enumerate(batches):
            part = tmpdir / f"part{bi:03d}.mp4"
            if on_progress:
                on_progress(bi / len(batches) * 0.9, f"segment batch {bi + 1}/{len(batches)}")

            if audio_override is not None and audio_override.exists():
                input_args = ["-y", "-i", str(source), "-i", str(audio_override)]
                graph = _build_dual_input_graph(batch, want_video)
            else:
                input_args = ["-y", "-i", str(source)]
                graph = build_filtergraph(batch, want_video)

            ffmpeg.run_filtergraph(
                input_args, graph,
                _output_args(fmt, want_video) + [str(part)],
                total_duration=sum(r.duration for r in batch),
            )
            parts.append(part)

        if on_progress:
            on_progress(0.95, "joining")

        listing = tmpdir / "parts.txt"
        listing.write_text(
            "\n".join(f"file '{p.as_posix()}'" for p in parts), encoding="utf-8"
        )
        # Parts share an encoder config, so concat can stream-copy here.
        ffmpeg.run([
            "-y", "-f", "concat", "-safe", "0", "-i", str(listing),
            "-c", "copy", str(dest),
        ])
        return dest
    finally:
        import shutil

        shutil.rmtree(tmpdir, ignore_errors=True)


# ------------------------------------------------------------------ subtitles


def _fmt_srt(t: float) -> str:
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def _fmt_vtt(t: float) -> str:
    return _fmt_srt(t).replace(",", ".")


def build_subtitles(
    words: Sequence[Word],
    removed: set[int],
    ranges: Sequence[TimeRange],
    fmt: ExportFormat,
    *,
    max_chars: int = 42,
    max_gap: float = 0.8,
) -> str:
    """Generate subtitles timed against the EDITED file, not the source.

    Every surviving word is mapped through `source_to_edited`, so the cues line up
    with the exported video rather than the original.
    """
    cues: list[tuple[float, float, str]] = []
    cur: list[str] = []
    cur_start: float | None = None
    cur_end: float = 0.0

    for w in words:
        if w.id in removed:
            continue
        start = source_to_edited(ranges, w.start)
        end = source_to_edited(ranges, w.end)
        if start is None or end is None:
            continue  # word sits inside a cut

        too_long = cur and len(" ".join(cur)) + len(w.text) + 1 > max_chars
        big_gap = cur_start is not None and start - cur_end > max_gap

        if too_long or big_gap:
            cues.append((cur_start or 0.0, cur_end, " ".join(cur)))
            cur, cur_start = [], None

        if cur_start is None:
            cur_start = start
        cur.append(w.text)
        cur_end = end

    if cur and cur_start is not None:
        cues.append((cur_start, cur_end, " ".join(cur)))

    if fmt is ExportFormat.VTT:
        out = ["WEBVTT", ""]
        for start, end, text in cues:
            out.append(f"{_fmt_vtt(start)} --> {_fmt_vtt(end)}")
            out.append(text)
            out.append("")
        return "\n".join(out)

    out = []
    for i, (start, end, text) in enumerate(cues, 1):
        out.append(str(i))
        out.append(f"{_fmt_srt(start)} --> {_fmt_srt(end)}")
        out.append(text)
        out.append("")
    return "\n".join(out)
