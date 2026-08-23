"""Studio Sound rendering and A/B preview."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException

from .. import store
from ..audio import studio_sound
from ..jobs import registry
from ..models import JobView, StudioSoundSettings
from .projects import get_project_or_404

router = APIRouter(prefix="/api/projects", tags=["audio"])


@router.get("/{project_id}/studio-sound", response_model=StudioSoundSettings)
def get_studio_sound(project_id: str) -> StudioSoundSettings:
    return get_project_or_404(project_id).edl.studio_sound


@router.get("/studio-sound/capabilities")
def capabilities() -> dict:
    """Whether Tier 2 ML denoise is installed. Tier 1 is always available."""
    return {
        "dsp": True,
        "ml_denoise": studio_sound.ml_denoise_available(),
        "ml_hint": "pip install -r requirements-ml.txt to enable ML denoise",
    }


@router.post("/{project_id}/studio-sound/render", response_model=JobView)
def render_studio_sound(project_id: str, cfg: StudioSoundSettings) -> JobView:
    """Render enhanced audio for the whole track as a background job.

    Rendering the full track (rather than per-clip) is what makes the A/B toggle
    instant in the UI -- the player swaps audio source with no re-render.
    """
    project = get_project_or_404(project_id)
    if project.media is None:
        raise HTTPException(400, "Project media has not been probed")

    if cfg.ml_denoise and not studio_sound.ml_denoise_available():
        raise HTTPException(
            400,
            "ML denoise is not installed. Run: pip install -r requirements-ml.txt "
            "(or turn it off to use the DSP chain, which needs no extra install).",
        )

    sig = studio_sound.signature(cfg)
    existing = project.edl.studio_sound

    # Already rendered with these exact settings -- nothing to do.
    if (
        existing.rendered_signature == sig
        and existing.rendered_path
        and Path(existing.rendered_path).exists()
    ):
        project.edl.studio_sound = cfg.model_copy(
            update={"rendered_path": existing.rendered_path, "rendered_signature": sig}
        )
        store.save(project)
        job = registry.submit(
            "studio-sound", lambda report: {"cached": True}, project_id=project_id
        )
        return job.view()

    source = store.source_path(project)
    dest = store.derived_path(project_id, f"enhanced-{sig}.m4a")
    plain = store.derived_path(project_id, "original.m4a")
    duration = project.media.duration

    def work(report) -> dict:
        report(0.02, "preparing")
        # The unprocessed A-side, in a matching codec so the comparison is honest.
        if not plain.exists():
            studio_sound.extract_plain_audio(source, plain, duration)

        studio_sound.render(source, dest, cfg, duration, report)

        proj = store.load(project_id)
        if proj is None:
            raise RuntimeError("Project disappeared during render")
        proj.edl.studio_sound = cfg.model_copy(
            update={"rendered_path": str(dest), "rendered_signature": sig}
        )
        store.save(proj)

        return {"path": str(dest), "signature": sig}

    job = registry.submit(
        "studio-sound", work, project_id=project_id, message="queued"
    )
    return job.view()


@router.post("/{project_id}/studio-sound/toggle", response_model=StudioSoundSettings)
def toggle_studio_sound(project_id: str, enabled: bool) -> StudioSoundSettings:
    """Flip the A/B switch. Cheap -- it only changes which rendered file plays."""
    project = get_project_or_404(project_id)
    project.edl.studio_sound.enabled = enabled
    store.save(project)
    return project.edl.studio_sound


@router.get("/{project_id}/studio-sound/loudness")
def measure(project_id: str) -> dict:
    """Measured loudness of source vs enhanced, for verifying the -16 LUFS target."""
    project = get_project_or_404(project_id)
    out: dict = {"target_lufs": -16.0}

    source = store.source_path(project)
    if source.exists():
        from ..media.ffmpeg import measure_loudness

        out["source"] = measure_loudness(source)

        rendered = project.edl.studio_sound.rendered_path
        if rendered and Path(rendered).exists():
            out["enhanced"] = measure_loudness(Path(rendered))

    return out
