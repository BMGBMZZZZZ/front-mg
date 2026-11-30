import type { BatchResult, Capabilities, Issue, LoadflowResult, Model, N1Row, ScResult, TypicalValue, Zone } from './types'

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
  shortcircuit: (model: Model, engine: string) =>
    call<{ ran: boolean; validation: Issue[]; result: ScResult | null; zones: Zone[] }>('/shortcircuit', {
      method: 'POST', body: JSON.stringify({ model, engine }),
    }),
  n1: (model: Model, engine: string) =>
    call<{ rows: N1Row[] }>('/n1', { method: 'POST', body: JSON.stringify({ model, engine }) }),
  batch: (model: Model, engine: string) =>
    call<BatchResult>('/batch', { method: 'POST', body: JSON.stringify({ model, engine }) }),
  typical: () => call<TypicalValue[]>('/typical-values'),
  projects: () => call<string[]>('/projects'),
  loadProject: (name: string) => call<Model>(`/projects/${encodeURIComponent(name)}`),
  saveProject: (name: string, model: Model) =>
    call<{ saved: string }>(`/projects/${encodeURIComponent(name)}`, { method: 'PUT', body: JSON.stringify(model) }),
}
