import type {
  ExportEstimate,
  ExportFormat,
  FillerReport,
  Health,
  JobView,
  Project,
  ProjectSummary,
  SilenceReport,
  StudioSoundSettings,
  Timeline,
} from './types'

const BASE = '/api'

class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
    this.name = 'ApiError'
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: {
      ...(init?.body && !(init.body instanceof FormData)
        ? { 'Content-Type': 'application/json' }
        : {}),
      ...init?.headers,
    },
  })

  if (!res.ok) {
    // FastAPI puts the useful message in `detail`; surface it rather than a status code.
    let detail = res.statusText
    try {
      const body = await res.json()
      detail = body.detail ?? detail
      if (Array.isArray(detail)) detail = detail.map((d: any) => d.msg).join(', ')
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(detail, res.status)
  }

  if (res.status === 204) return undefined as T
  return res.json() as Promise<T>
}

export const api = {
  health: () => request<Health>('/health'),

  listProjects: () => request<ProjectSummary[]>('/projects'),
  getProject: (id: string) => request<Project>(`/projects/${id}`),
  deleteProject: (id: string) => request<void>(`/projects/${id}`, { method: 'DELETE' }),

  /** Upload with progress -- fetch cannot report upload progress, so this uses XHR. */
  uploadProject(file: File, onProgress?: (fraction: number) => void): Promise<Project> {
    return new Promise((resolve, reject) => {
      const form = new FormData()
      form.append('file', file)

      const xhr = new XMLHttpRequest()
      xhr.open('POST', `${BASE}/projects`)

      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable && onProgress) onProgress(e.loaded / e.total)
      }
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) {
          resolve(JSON.parse(xhr.responseText))
        } else {
          let detail = `Upload failed (${xhr.status})`
          try {
            detail = JSON.parse(xhr.responseText).detail ?? detail
          } catch {
            /* ignore */
          }
          reject(new ApiError(detail, xhr.status))
        }
      }
      xhr.onerror = () => reject(new ApiError('Network error during upload', 0))
      xhr.send(form)
    })
  },

  getPeaks: (id: string) => request<{ peaks: number[]; duration: number }>(`/projects/${id}/peaks`),
  getTimeline: (id: string) => request<Timeline>(`/projects/${id}/timeline`),

  patchEdl: (id: string, patch: { removed_word_ids?: number[]; gap_overrides?: unknown[] }) =>
    request<Project>(`/projects/${id}/edl`, {
      method: 'PATCH',
      body: JSON.stringify(patch),
    }),

  resetEdl: (id: string) => request<Project>(`/projects/${id}/edl/reset`, { method: 'POST' }),

  transcribe: (id: string, model?: string) =>
    request<JobView>(`/projects/${id}/transcribe${model ? `?model=${model}` : ''}`, {
      method: 'POST',
    }),

  getFillers: (id: string) => request<FillerReport>(`/projects/${id}/fillers`),
  applyFillers: (id: string, labels?: string[]) =>
    request<Project>(`/projects/${id}/fillers/apply`, {
      method: 'POST',
      body: JSON.stringify(labels ?? null),
    }),

  getSilences: (id: string, threshold?: number, target?: number) => {
    const q = new URLSearchParams()
    if (threshold != null) q.set('threshold', String(threshold))
    if (target != null) q.set('target', String(target))
    const qs = q.toString()
    return request<SilenceReport>(`/projects/${id}/silences${qs ? `?${qs}` : ''}`)
  },
  applySilences: (id: string, threshold?: number, target?: number) => {
    const q = new URLSearchParams()
    if (threshold != null) q.set('threshold', String(threshold))
    if (target != null) q.set('target', String(target))
    const qs = q.toString()
    return request<Project>(`/projects/${id}/silences/apply${qs ? `?${qs}` : ''}`, {
      method: 'POST',
    })
  },

  studioCapabilities: () =>
    request<{ dsp: boolean; ml_denoise: boolean; ml_hint: string }>(
      '/projects/studio-sound/capabilities',
    ),
  renderStudioSound: (id: string, cfg: Partial<StudioSoundSettings>) =>
    request<JobView>(`/projects/${id}/studio-sound/render`, {
      method: 'POST',
      body: JSON.stringify({
        enabled: true,
        strength: 'balanced',
        ml_denoise: false,
        rendered_path: null,
        rendered_signature: null,
        ...cfg,
      }),
    }),
  toggleStudioSound: (id: string, enabled: boolean) =>
    request<StudioSoundSettings>(`/projects/${id}/studio-sound/toggle?enabled=${enabled}`, {
      method: 'POST',
    }),
  getLoudness: (id: string) => request<Record<string, any>>(`/projects/${id}/studio-sound/loudness`),

  exportEstimate: (id: string) => request<ExportEstimate>(`/projects/${id}/export/estimate`),
  startExport: (id: string, format: ExportFormat, applyStudioSound: boolean) =>
    request<JobView>(`/projects/${id}/export`, {
      method: 'POST',
      body: JSON.stringify({ format, apply_studio_sound: applyStudioSound }),
    }),
  downloadUrl: (id: string, filename: string) =>
    `${BASE}/projects/${id}/export/download?filename=${encodeURIComponent(filename)}`,

  getJob: (jobId: string) => request<JobView>(`/jobs/${jobId}`),

  mediaUrl: (id: string, variant: 'source' | 'enhanced' | 'original-audio' = 'source') =>
    `${BASE}/projects/${id}/media?variant=${variant}`,

  /**
   * Subscribe to a job's progress.
   *
   * Falls back to polling if the EventSource errors, so a proxy that mangles SSE
   * degrades to a slower update rather than a permanently stuck progress bar.
   */
  watchJob(
    jobId: string,
    onUpdate: (job: JobView) => void,
    onDone: (job: JobView) => void,
  ): () => void {
    let closed = false
    let poller: number | undefined
    const source = new EventSource(`${BASE}/jobs/${jobId}/events`)

    const finish = (job: JobView) => {
      if (closed) return
      closed = true
      source.close()
      if (poller) window.clearInterval(poller)
      onDone(job)
    }

    source.onmessage = (event) => {
      const job = JSON.parse(event.data) as JobView
      onUpdate(job)
      if (job.state === 'done' || job.state === 'failed') finish(job)
    }

    source.onerror = () => {
      if (closed) return
      source.close()
      poller = window.setInterval(async () => {
        try {
          const job = await api.getJob(jobId)
          onUpdate(job)
          if (job.state === 'done' || job.state === 'failed') finish(job)
        } catch {
          /* keep polling; the server may still be starting */
        }
      }, 1200)
    }

    return () => {
      closed = true
      source.close()
      if (poller) window.clearInterval(poller)
    }
  },
}

export { ApiError }
