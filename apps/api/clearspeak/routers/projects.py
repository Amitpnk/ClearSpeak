"""Project lifecycle: create (upload), read, patch the EDL, stream media."""

from __future__ import annotations

import mimetypes
import re
import shutil
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse

from .. import store
from ..config import settings
from ..edit.edl import compute_kept_ranges, invert_ranges, total_duration
from ..media import ffmpeg
from ..media.peaks import extract_peaks
from ..models import (
    Edl,
    EdlPatch,
    Project,
    ProjectSummary,
    TimeRange,
)

router = APIRouter(prefix="/api/projects", tags=["projects"])

_SAFE_NAME = re.compile(r"[^A-Za-z0-9._-]+")
CHUNK = 1024 * 1024


def _safe_filename(name: str) -> str:
    cleaned = _SAFE_NAME.sub("_", Path(name).name).strip("._") or "media"
    return cleaned[:120]


def get_project_or_404(project_id: str) -> Project:
    project = store.load(project_id)
    if project is None:
        raise HTTPException(404, f"Project {project_id} not found")
    return project


@router.get("", response_model=list[ProjectSummary])
def list_projects() -> list[ProjectSummary]:
    return store.list_projects()


@router.post("", response_model=Project, status_code=201)
async def create_project(file: UploadFile = File(...)) -> Project:
    """Upload media, probe it, and extract the waveform envelope.

    Peaks are extracted eagerly because the waveform is the first thing the user
    sees, and it makes the app feel alive before transcription has even started.
    """
    filename = _safe_filename(file.filename or "media.mp4")
    name = Path(file.filename or "Untitled").stem or "Untitled"

    project = store.create(name=name, source_filename=filename)
    dest = store.paths(project.id)["source"] / filename

    try:
        with dest.open("wb") as out:
            while chunk := await file.read(CHUNK):
                out.write(chunk)
    except Exception as exc:  # noqa: BLE001
        store.delete(project.id)
        raise HTTPException(500, f"Upload failed: {exc}") from exc

    if dest.stat().st_size == 0:
        store.delete(project.id)
        raise HTTPException(400, "Uploaded file is empty")

    try:
        project.media = ffmpeg.probe(dest)
    except Exception as exc:  # noqa: BLE001
        store.delete(project.id)
        raise HTTPException(
            400, f"Could not read that media file -- is it a valid video or audio file? ({exc})"
        ) from exc

    if project.media.duration <= 0:
        store.delete(project.id)
        raise HTTPException(400, "Media has no readable duration")

    if not project.media.has_audio:
        store.delete(project.id)
        raise HTTPException(
            400, "That file has no audio track, so there is nothing to transcribe."
        )

    store.save(project)

    try:
        peaks = extract_peaks(dest, project.media.duration)
        store.save_peaks(project.id, peaks)
    except Exception:  # noqa: BLE001 - waveform is cosmetic; never block on it
        store.save_peaks(project.id, [])

    return project


@router.get("/{project_id}", response_model=Project)
def get_project(project_id: str) -> Project:
    return get_project_or_404(project_id)


@router.delete("/{project_id}", status_code=204)
def delete_project(project_id: str) -> Response:
    if not store.delete(project_id):
        raise HTTPException(404, "Project not found")
    return Response(status_code=204)


@router.get("/{project_id}/peaks")
def get_peaks(project_id: str) -> dict:
    project = get_project_or_404(project_id)
    return {
        "peaks": store.load_peaks(project_id),
        "duration": project.media.duration if project.media else 0.0,
    }


# ------------------------------------------------------------------- the EDL


@router.get("/{project_id}/timeline")
def get_timeline(project_id: str) -> dict:
    """The derived timeline: what survives, what was cut, and how long it now runs."""
    project = get_project_or_404(project_id)
    duration = project.media.duration if project.media else 0.0
    peaks = store.load_peaks(project_id)

    kept = compute_kept_ranges(
        project.words, project.edl, duration, peaks,
        pad_s=settings.cut_pad_s, snap_window_s=settings.snap_window_s,
    )
    return {
        "kept": [r.model_dump() for r in kept],
        "cuts": [r.model_dump() for r in invert_ranges(kept, duration)],
        "source_duration": duration,
        "edited_duration": total_duration(kept),
    }


@router.patch("/{project_id}/edl", response_model=Project)
def patch_edl(project_id: str, patch: EdlPatch) -> Project:
    """Apply a partial EDL update. Absent fields are left untouched."""
    project = get_project_or_404(project_id)

    if patch.removed_word_ids is not None:
        valid = {w.id for w in project.words}
        project.edl.removed_word_ids = {i for i in patch.removed_word_ids if i in valid}
    if patch.gap_overrides is not None:
        project.edl.gap_overrides = patch.gap_overrides

    store.save(project)
    return project


@router.post("/{project_id}/edl/reset", response_model=Project)
def reset_edl(project_id: str) -> Project:
    """Restore every cut. Studio Sound settings survive -- they are not edits."""
    project = get_project_or_404(project_id)
    studio = project.edl.studio_sound
    project.edl = Edl(studio_sound=studio)
    store.save(project)
    return project


# ------------------------------------------------------------ media streaming


@router.get("/{project_id}/media")
def stream_media(project_id: str, request: Request, variant: str = "source"):
    """Serve media with HTTP range support.

    Range requests are required, not optional: without them the browser cannot
    seek, and seeking is how the entire editor works.
    """
    project = get_project_or_404(project_id)

    if variant == "source":
        path = store.source_path(project)
    elif variant == "enhanced":
        rendered = project.edl.studio_sound.rendered_path
        if not rendered:
            raise HTTPException(404, "Studio Sound has not been rendered yet")
        path = Path(rendered)
    elif variant == "original-audio":
        path = store.derived_path(project_id, "original.m4a")
    else:
        raise HTTPException(400, f"Unknown variant {variant!r}")

    if not path.exists():
        raise HTTPException(404, "Media file not found")

    return _ranged_file_response(path, request)


def _ranged_file_response(path: Path, request: Request):
    file_size = path.stat().st_size
    media_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    range_header = request.headers.get("range")

    if not range_header:
        return FileResponse(
            path,
            media_type=media_type,
            headers={"Accept-Ranges": "bytes", "Cache-Control": "no-cache"},
        )

    match = re.match(r"bytes=(\d+)-(\d*)", range_header)
    if not match:
        raise HTTPException(416, "Malformed Range header")

    start = int(match.group(1))
    end = int(match.group(2)) if match.group(2) else file_size - 1
    end = min(end, file_size - 1)

    if start > end or start >= file_size:
        return Response(
            status_code=416, headers={"Content-Range": f"bytes */{file_size}"}
        )

    def iterator():
        remaining = end - start + 1
        with path.open("rb") as fh:
            fh.seek(start)
            while remaining > 0:
                data = fh.read(min(CHUNK, remaining))
                if not data:
                    break
                remaining -= len(data)
                yield data

    return StreamingResponse(
        iterator(),
        status_code=206,
        media_type=media_type,
        headers={
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(end - start + 1),
            "Cache-Control": "no-cache",
        },
    )
