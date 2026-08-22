"""ClearSpeak API entry point."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse

from . import store
from .config import BinaryNotFound, ensure_dirs, ffmpeg_path, ffprobe_path, settings
from .jobs import registry
from .models import JobView
from .routers import audio, export, projects, transcribe


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_dirs()
    # The registry publishes progress from worker threads, so it needs a handle
    # on the running loop to hop back onto it safely.
    registry.bind_loop(asyncio.get_running_loop())
    yield
    registry.shutdown()


app = FastAPI(
    title="ClearSpeak API",
    version="0.1.0",
    description="Text-based video editing: the transcript is the timeline.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Range", "Accept-Ranges", "Content-Length"],
)

jobs_router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@jobs_router.get("/{job_id}", response_model=JobView)
def get_job(job_id: str) -> JobView:
    job = registry.get(job_id)
    if job is None:
        raise HTTPException(404, "Job not found")
    return job.view()


@jobs_router.get("/{job_id}/events")
async def job_events(job_id: str):
    """Server-sent progress for a long-running job.

    Transcription runs for minutes on CPU; this stream is what keeps the UI
    honest about what is happening instead of showing a dead spinner.
    """
    if registry.get(job_id) is None:
        raise HTTPException(404, "Job not found")

    return StreamingResponse(
        registry.stream(job_id),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # stops proxies from buffering the stream
        },
    )


@app.get("/api/health")
def health() -> dict:
    """Report whether the external toolchain is actually usable.

    The UI surfaces this on startup, because a missing ffmpeg should present as a
    clear message rather than as a confusing failure on first upload.
    """
    out: dict = {"status": "ok", "version": "0.1.0"}
    try:
        out["ffmpeg"] = ffmpeg_path()
    except BinaryNotFound as exc:
        out["status"] = "degraded"
        out["ffmpeg"] = None
        out["error"] = str(exc)

    out["ffprobe"] = ffprobe_path()
    out["whisper_model"] = settings.whisper_model
    out["projects"] = len(store.list_projects())
    return out


app.include_router(projects.router)
app.include_router(transcribe.router)
app.include_router(audio.router)
app.include_router(export.router)
app.include_router(jobs_router)
