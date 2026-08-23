"""Export the edited timeline to a file."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse

from .. import store
from ..config import settings
from ..edit.edl import compute_kept_ranges, total_duration
from ..jobs import registry
from ..media import export as exporter
from ..models import ExportFormat, ExportRequest, JobView
from .projects import get_project_or_404

router = APIRouter(prefix="/api/projects", tags=["export"])

_SAFE = re.compile(r"[^A-Za-z0-9._-]+")


@router.post("/{project_id}/export", response_model=JobView)
def start_export(project_id: str, req: ExportRequest) -> JobView:
    """Render the edited timeline as a background job."""
    project = get_project_or_404(project_id)
    if project.media is None:
        raise HTTPException(400, "Project media has not been probed")

    duration = project.media.duration
    peaks = store.load_peaks(project_id)
    ranges = compute_kept_ranges(
        project.words, project.edl, duration, peaks,
        pad_s=settings.cut_pad_s, snap_window_s=settings.snap_window_s,
    )
    if not ranges:
        raise HTTPException(
            400, "Nothing left to export -- every word has been removed."
        )

    stem = _SAFE.sub("_", project.name).strip("._") or "clearspeak"
    dest = store.export_path(project_id, f"{stem}-edited.{req.format.value}")

    # Subtitles are pure text; render them synchronously and return immediately.
    if req.format in (ExportFormat.SRT, ExportFormat.VTT):
        text = exporter.build_subtitles(
            project.words, project.edl.removed_word_ids, ranges, req.format
        )
        dest.write_text(text, encoding="utf-8")
        job = registry.submit(
            "export",
            lambda report: {"path": str(dest), "filename": dest.name},
            project_id=project_id,
        )
        return job.view()

    source = store.source_path(project)
    studio = project.edl.studio_sound
    audio_override: Path | None = None
    if req.apply_studio_sound and studio.enabled and studio.rendered_path:
        candidate = Path(studio.rendered_path)
        if candidate.exists():
            audio_override = candidate

    has_video = project.media.has_video
    edited_len = total_duration(ranges)

    def work(report) -> dict:
        report(0.02, "preparing timeline")
        exporter.export_media(
            source, dest, ranges,
            fmt=req.format,
            has_video=has_video,
            audio_override=audio_override,
            on_progress=report,
        )
        return {
            "path": str(dest),
            "filename": dest.name,
            "duration": edited_len,
            "segments": len(ranges),
            "studio_sound": audio_override is not None,
        }

    job = registry.submit("export", work, project_id=project_id, message="queued")
    return job.view()


@router.get("/{project_id}/export/download")
def download(project_id: str, filename: str):
    """Serve a finished export as an attachment."""
    get_project_or_404(project_id)

    safe = Path(filename).name  # never trust a path from the client
    path = store.export_path(project_id, safe)
    if not path.exists():
        raise HTTPException(404, "Export not found")

    return FileResponse(path, filename=safe, media_type="application/octet-stream")


@router.get("/{project_id}/export/estimate")
def estimate(project_id: str) -> dict:
    """What the export will contain, shown before the user commits to a render."""
    project = get_project_or_404(project_id)
    duration = project.media.duration if project.media else 0.0
    peaks = store.load_peaks(project_id)

    ranges = compute_kept_ranges(
        project.words, project.edl, duration, peaks,
        pad_s=settings.cut_pad_s, snap_window_s=settings.snap_window_s,
    )
    edited = total_duration(ranges)
    return {
        "source_duration": duration,
        "edited_duration": edited,
        "removed_duration": max(0.0, duration - edited),
        "segments": len(ranges),
        "removed_words": len(project.edl.removed_word_ids),
        "has_video": project.media.has_video if project.media else False,
    }
