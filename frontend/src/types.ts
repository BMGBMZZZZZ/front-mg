// 与后端 mgsim/model.py 的规范数据模型一一对应。
export type Kind =
  | 'bus' | 'ext_grid' | 'line' | 'trafo' | 'load' | 'sgen' | 'storage' | 'syncgen' | 'switch'

export interface El {
  id: string
  name: string
  in_service: boolean
  x: number
  y: number
  rot: 0 | 90
  [key: string]: unknown
}

export interface VoltageLimit {
  vn_min_kv: number
  vn_max_kv: number
  lower_pct: number
  upper_pct: number
  basis: string
}

export interface Meta {
  name: string
  standard: 'CN' | 'IEC'
  f_hz: number
  sn_base_mva: number
  voltage_limits: VoltageLimit[]
  max_loading_percent: number
  notes: string
}

export type CollKey =
  | 'buses' | 'ext_grids' | 'lines' | 'trafos' | 'loads' | 'sgens' | 'storages' | 'syncgens' | 'switches'

export type Model = { schema_version: string; meta: Meta } & Record<CollKey, El[]>

export interface Issue {
  severity: 'error' | 'warning' | 'info'
  code: string
  element: string | null
  message: string
}

export interface BusResult {
  energized: boolean
  vm_pu: number | null
  va_deg: number | null
  v_kv: number | null
  deviation_pct: number | null
  violation: boolean
}

export interface BranchResult {
  kind: string
  energized: boolean
  loading_percent: number | null
  i_ka: number | null
  p_from_mw: number | null
  q_from_mvar: number | null
  p_to_mw: number | null
  q_to_mvar: number | null
  pl_mw: number | null
  violation: boolean
}

export interface InjectionResult {
  kind: string
  energized: boolean
  p_mw: number | null
  q_mvar: number | null
  s_loading_percent: number | null
}

export interface IslandResult {
  index: number
  mode: 'grid' | 'island' | 'dead'
  buses: string[]
  converged: boolean
  forming: string[]
  f_hz: number | null
  delta_f_hz: number | null
  p_load_mw: number
  p_gen_mw: number
  p_grid_mw: number
  losses_mw: number | null
}

export interface LoadflowResult {
  engine: string
  engine_version: string
  converged: boolean
  islands: IslandResult[]
  buses: Record<string, BusResult>
  branches: Record<string, BranchResult>
  injections: Record<string, InjectionResult>
  issues: Issue[]
}

export interface Capabilities {
  name: string
  label: string
  available: boolean
  version: string
  reason: string
  loadflow: boolean
  notes: string[]
}
