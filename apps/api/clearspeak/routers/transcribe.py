"""Transcription, filler detection, and silence detection."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from .. import store
from ..asr.base import get_provider
from ..config import settings
from ..edit.fillers import annotate_words, auto_selectable_word_ids, detect_fillers
from ..edit.edl import build_gap_overrides
from ..edit.silence import detect_silences
from ..jobs import registry
from ..media import ffmpeg
from ..models import (
    FillerReport,
    JobView,
    Project,
    SilenceReport,
    TranscriptStatus,
)
from .projects import get_project_or_404

router = APIRouter(prefix="/api/projects", tags=["transcribe"])


@router.post("/{project_id}/transcribe", response_model=JobView)
def start_transcription(project_id: str, model: str | None = None) -> JobView:
    """Kick off transcription as a background job.

    Returns immediately with a job id; the UI subscribes to /api/jobs/{id}/events
    for progress. On this hardware the job runs for minutes, so a synchronous
    endpoint would simply time out.
    """
    project = get_project_or_404(project_id)
    if project.media is None:
        raise HTTPException(400, "Project media has not been probed")

    running = [
        j for j in registry.list_for_project(project_id)
        if j.kind == "transcribe" and j.state.value in ("pending", "running")
    ]
    if running:
        return running[0].view()

    project.transcript_status = TranscriptStatus.RUNNING
    project.transcript_error = None
    store.save(project)

    source = store.source_path(project)
    wav = store.derived_path(project_id, "asr16k.wav")
    duration = project.media.duration
    model_size = model or settings.whisper_model

    def work(report) -> dict:
        try:
            report(0.01, "extracting audio")
            if not wav.exists():
                ffmpeg.extract_audio(source, wav)

            provider = get_provider("faster-whisper")
            if model_size:
                provider.model_size = model_size  # type: ignore[attr-defined]

            result = provider.transcribe(wav, duration, report)

            # Reload: the user may have renamed the project while this ran.
            proj = store.load(project_id)
            if proj is None:
                raise RuntimeError("Project disappeared during transcription")

            proj.words = result.words
            proj.segments = result.segments

            # Annotate fillers immediately so the transcript renders styled on
            # first paint rather than flashing plain and then re-rendering.
            fillers = detect_fillers(proj.words)
            annotate_words(proj.words, fillers)

            proj.transcript_status = TranscriptStatus.READY
            proj.transcript_error = None
            store.save(proj)

            return {
                "word_count": len(result.words),
                "segment_count": len(result.segments),
                "filler_count": fillers.total_count,
                "language": result.language,
            }
        except Exception as exc:
            proj = store.load(project_id)
            if proj is not None:
                proj.transcript_status = TranscriptStatus.FAILED
                proj.transcript_error = str(exc)
                store.save(proj)
            raise

    job = registry.submit(
        "transcribe", work, project_id=project_id, message="queued"
    )
    return job.view()


@router.get("/{project_id}/fillers", response_model=FillerReport)
def get_fillers(project_id: str) -> FillerReport:
    project = get_project_or_404(project_id)
    if not project.words:
        raise HTTPException(409, "Transcribe the project first")
    return detect_fillers(project.words)


@router.post("/{project_id}/fillers/apply", response_model=Project)
def apply_fillers(project_id: str, labels: list[str] | None = None) -> Project:
    """Remove filler words.

    With no `labels`, only auto-selectable groups (Tier A disfluencies and Tier C
    repetitions) are removed. Contextual Tier B words are NEVER included in that
    default -- removing "like" or "so" wholesale would rewrite what the speaker
    actually said. The user opts into those explicitly by naming them.
    """
    project = get_project_or_404(project_id)
    if not project.words:
        raise HTTPException(409, "Transcribe the project first")

    report = detect_fillers(project.words)

    if labels is None:
        target_ids = auto_selectable_word_ids(report)
    else:
        wanted = set(labels)
        target_ids = {
            wid
            for group in report.groups
            if group.label in wanted
            for cand in group.candidates
            for wid in cand.word_ids
        }

    project.edl.removed_word_ids |= target_ids
    store.save(project)
    return project


@router.get("/{project_id}/silences", response_model=SilenceReport)
def get_silences(
    project_id: str,
    threshold: float | None = None,
    target: float | None = None,
) -> SilenceReport:
    project = get_project_or_404(project_id)
    if not project.words:
        raise HTTPException(409, "Transcribe the project first")

    return detect_silences(
        project.words,
        threshold_s=threshold or settings.silence_threshold_s,
        target_s=target or settings.silence_target_s,
        duration=project.media.duration if project.media else None,
    )


@router.post("/{project_id}/silences/apply", response_model=Project)
def apply_silences(
    project_id: str,
    threshold: float | None = None,
    target: float | None = None,
) -> Project:
    """Shorten every long pause. Pauses are never removed outright."""
    project = get_project_or_404(project_id)
    if not project.words:
        raise HTTPException(409, "Transcribe the project first")

    project.edl.gap_overrides = build_gap_overrides(
        project.words,
        threshold_s=threshold or settings.silence_threshold_s,
        target_s=target or settings.silence_target_s,
    )
    store.save(project)
    return project
