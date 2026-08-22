"""Project persistence.

One directory per project, one JSON file for state. Chosen over SQLite because
the data is a single document per project, and a human-readable file makes the
EDL trivially inspectable while developing.

Writes are atomic (temp file + replace) so an interrupted save cannot leave a
project unopenable -- losing an edit is annoying, losing the whole project is not
acceptable.
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from .config import PROJECTS_DIR, ensure_dirs, project_dir
from .models import Project, ProjectSummary, TranscriptStatus

PROJECT_FILE = "project.json"
PEAKS_FILE = "peaks.json"
SOURCE_DIR = "source"
DERIVED_DIR = "derived"
EXPORT_DIR = "exports"

# Per-project locks: the API thread and a worker thread can both touch a project.
_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(project_id: str) -> threading.Lock:
    with _locks_guard:
        return _locks.setdefault(project_id, threading.Lock())


def new_project_id() -> str:
    return uuid.uuid4().hex[:12]


def paths(project_id: str) -> dict[str, Path]:
    root = project_dir(project_id)
    return {
        "root": root,
        "project": root / PROJECT_FILE,
        "peaks": root / PEAKS_FILE,
        "source": root / SOURCE_DIR,
        "derived": root / DERIVED_DIR,
        "exports": root / EXPORT_DIR,
    }


def create(name: str, source_filename: str) -> Project:
    ensure_dirs()
    pid = new_project_id()
    p = paths(pid)
    for key in ("root", "source", "derived", "exports"):
        p[key].mkdir(parents=True, exist_ok=True)

    project = Project(
        id=pid,
        name=name,
        created_at=time.time(),
        source_filename=source_filename,
        transcript_status=TranscriptStatus.NONE,
    )
    save(project)
    return project


def save(project: Project) -> None:
    """Atomically persist a project."""
    p = paths(project.id)
    p["root"].mkdir(parents=True, exist_ok=True)

    with _lock_for(project.id):
        tmp = p["project"].with_suffix(".json.tmp")
        payload = project.model_dump(mode="json")
        tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
        tmp.replace(p["project"])  # atomic on the same filesystem


def load(project_id: str) -> Project | None:
    path = paths(project_id)["project"]
    if not path.exists():
        return None
    try:
        return Project.model_validate_json(path.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - a corrupt project should not kill the app
        return None


def exists(project_id: str) -> bool:
    return paths(project_id)["project"].exists()


def list_projects() -> list[ProjectSummary]:
    ensure_dirs()
    out: list[ProjectSummary] = []
    for child in PROJECTS_DIR.iterdir():
        if not child.is_dir():
            continue
        project = load(child.name)
        if project is None:
            continue
        out.append(
            ProjectSummary(
                id=project.id,
                name=project.name,
                created_at=project.created_at,
                duration=project.media.duration if project.media else None,
                transcript_status=project.transcript_status,
            )
        )
    out.sort(key=lambda s: s.created_at, reverse=True)
    return out


def delete(project_id: str) -> bool:
    import shutil

    root = paths(project_id)["root"]
    if not root.exists():
        return False
    shutil.rmtree(root, ignore_errors=True)
    return True


# --------------------------------------------------------------------- peaks


def save_peaks(project_id: str, peaks: list[float]) -> None:
    paths(project_id)["peaks"].write_text(json.dumps(peaks), encoding="utf-8")


def load_peaks(project_id: str) -> list[float]:
    path = paths(project_id)["peaks"]
    if not path.exists():
        return []
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return []


# --------------------------------------------------------------- source media


def source_path(project: Project) -> Path:
    return paths(project.id)["source"] / project.source_filename


def derived_path(project_id: str, name: str) -> Path:
    d = paths(project_id)["derived"]
    d.mkdir(parents=True, exist_ok=True)
    return d / name


def export_path(project_id: str, name: str) -> Path:
    d = paths(project_id)["exports"]
    d.mkdir(parents=True, exist_ok=True)
    return d / name
