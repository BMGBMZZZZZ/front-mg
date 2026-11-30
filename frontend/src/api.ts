import type { Capabilities, Issue, LoadflowResult, Model } from './types'

async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const r = await fetch(`/api${path}`, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!r.ok) {
    let detail = r.statusText
    try {
      const body = await r.json()
      detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
    } catch { /* 非 JSON 响应 */ }
    throw new Error(detail)
  }
  return r.json() as Promise<T>
}

export const api = {
  engines: () => call<Capabilities[]>('/engines'),
  example: (name: string) => call<Model>(`/examples/${name}`),
  validate: (model: Model) => call<Issue[]>('/validate', { method: 'POST', body: JSON.stringify(model) }),
  loadflow: (model: Model, engine: string) =>
    call<{ ran: boolean; validation: Issue[]; result: LoadflowResult | null }>('/loadflow', {
      method: 'POST', body: JSON.stringify({ model, engine }),
    }),
  projects: () => call<string[]>('/projects'),
  loadProject: (name: string) => call<Model>(`/projects/${encodeURIComponent(name)}`),
  saveProject: (name: string, model: Model) =>
    call<{ saved: string }>(`/projects/${encodeURIComponent(name)}`, { method: 'PUT', body: JSON.stringify(model) }),
}
