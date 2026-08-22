"""In-process job registry with SSE progress.

Transcription can run for minutes on a CPU-only machine, so progress is not a
nicety here -- it is the difference between a usable app and one that looks
hung. Every long operation runs as a Job and streams progress to the UI.

Deliberately no Redis/Celery: this is a single-user local app, and an in-process
registry with asyncio queues is the right amount of machinery.
"""

from __future__ import annotations

import asyncio
import contextlib
import time
import traceback
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Any

from .models import JobState, JobView


@dataclass
class Job:
    id: str
    kind: str
    project_id: str | None = None
    state: JobState = JobState.PENDING
    progress: float = 0.0
    message: str = ""
    result: dict[str, Any] | None = None
    error: str | None = None
    started_at: float = field(default_factory=time.time)
    finished_at: float | None = None
    subscribers: list[asyncio.Queue] = field(default_factory=list)

    def eta_s(self) -> float | None:
        """Estimate remaining seconds from observed throughput so far.

        A progress bar without an ETA still leaves the user guessing whether a
        five-minute transcription is stuck.
        """
        if self.state is not JobState.RUNNING or self.progress <= 0.01:
            return None
        elapsed = time.time() - self.started_at
        return max(0.0, elapsed / self.progress - elapsed)

    def view(self) -> JobView:
        return JobView(
            id=self.id,
            kind=self.kind,
            state=self.state,
            progress=round(self.progress, 4),
            message=self.message,
            result=self.result,
            error=self.error,
            eta_s=self.eta_s(),
        )


class JobRegistry:
    """Owns every running job and fans progress out to SSE subscribers."""

    def __init__(self, max_workers: int = 2) -> None:
        self._jobs: dict[str, Job] = {}
        # Whisper and ffmpeg are CPU-bound and release the GIL; a small pool keeps
        # a long transcription from monopolising a 4-core machine.
        self._pool = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="cs-job")
        self._loop: asyncio.AbstractEventLoop | None = None

    def bind_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def get(self, job_id: str) -> Job | None:
        return self._jobs.get(job_id)

    def list_for_project(self, project_id: str) -> list[Job]:
        return [j for j in self._jobs.values() if j.project_id == project_id]

    # ------------------------------------------------------------- publishing

    def _publish(self, job: Job) -> None:
        """Push the current job state to every subscriber, from any thread."""
        if self._loop is None:
            return
        view = job.view().model_dump(mode="json")
        for q in list(job.subscribers):
            with contextlib.suppress(RuntimeError):
                self._loop.call_soon_threadsafe(q.put_nowait, view)

    def update(self, job_id: str, progress: float | None = None, message: str | None = None) -> None:
        job = self._jobs.get(job_id)
        if job is None:
            return
        if progress is not None:
            job.progress = max(0.0, min(1.0, progress))
        if message is not None:
            job.message = message
        self._publish(job)

    # ---------------------------------------------------------------- running

    def submit(
        self,
        kind: str,
        fn: Callable[..., dict[str, Any] | None],
        *,
        project_id: str | None = None,
        message: str = "",
    ) -> Job:
        """Queue `fn` on the worker pool.

        `fn` receives a `report(progress, message)` callback as its first argument
        so long operations can stream their own progress.
        """
        job = Job(id=uuid.uuid4().hex[:12], kind=kind, project_id=project_id, message=message)
        self._jobs[job.id] = job

        def report(progress: float, msg: str = "") -> None:
            self.update(job.id, progress, msg or None)

        def runner() -> None:
            job.state = JobState.RUNNING
            job.started_at = time.time()
            self._publish(job)
            try:
                job.result = fn(report) or {}
                job.state = JobState.DONE
                job.progress = 1.0
                job.message = "complete"
            except Exception as exc:  # noqa: BLE001 - surfaced to the UI verbatim
                job.state = JobState.FAILED
                job.error = str(exc) or exc.__class__.__name__
                job.message = "failed"
                traceback.print_exc()
            finally:
                job.finished_at = time.time()
                self._publish(job)
                # Wake any SSE stream still waiting so it can close cleanly.
                for q in list(job.subscribers):
                    if self._loop is not None:
                        with contextlib.suppress(RuntimeError):
                            self._loop.call_soon_threadsafe(q.put_nowait, None)

        self._pool.submit(runner)
        return job

    # -------------------------------------------------------------------- SSE

    async def stream(self, job_id: str):
        """Yield SSE frames for a job until it reaches a terminal state."""
        job = self._jobs.get(job_id)
        if job is None:
            return

        queue: asyncio.Queue = asyncio.Queue()
        job.subscribers.append(queue)
        try:
            # Send current state immediately so a late subscriber is never blank.
            yield _sse(job.view().model_dump(mode="json"))

            if job.state in (JobState.DONE, JobState.FAILED):
                return

            while True:
                try:
                    payload = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"  # keep proxies from closing the stream
                    continue

                if payload is None:
                    break
                yield _sse(payload)
                if payload.get("state") in ("done", "failed"):
                    break
        finally:
            if queue in job.subscribers:
                job.subscribers.remove(queue)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


def _sse(payload: dict) -> str:
    import json

    return f"data: {json.dumps(payload)}\n\n"


registry = JobRegistry()
