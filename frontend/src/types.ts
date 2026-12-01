// 与后端 mgsim/model.py 的规范数据模型一一对应。
export type Kind =
  | 'bus' | 'ext_grid' | 'line' | 'trafo' | 'load' | 'sgen' | 'storage' | 'syncgen' | 'switch' | 'grounding' | 'comp'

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
  grounding: { vn_min_kv: number; vn_max_kv: number; mode: string }[]
  lv_tol_percent: 6 | 10
  sc_tk_s: number
  dispatch: Dispatch
  ts_step_min: 15 | 60
  ts_days: number | null
  ts_control: { mode: 'open' | 'closed'; vv_dead_pu: number; vv_full_pu: number; max_iter: number; curtail_scope: 'local' | 'coordinated' }
  ts_store_series: boolean
  notes: string
}

export type CollKey =
  | 'buses' | 'ext_grids' | 'lines' | 'trafos' | 'loads' | 'sgens' | 'storages' | 'syncgens' | 'switches'
  | 'grounding_devices' | 'compensators'

export type OpState = Record<string, Record<string, unknown>>
export interface Scenario { id: string; name: string; state: OpState }
export interface Profile { id: string; name: string; kind: 'load' | 'pv' | 'wind' | 'other'; step_min: 15 | 60; values: number[]; note: string }
export interface Dispatch {
  strategy: 'self_consumption' | 'idle'
  p_import_max_mw: number | null
  p_export_max_mw: number | null
  soc_min_percent: number
  soc_max_percent: number
  eff_charge: number
  eff_discharge: number
}
export type Model = { schema_version: string; meta: Meta; scenarios: Scenario[]; profiles: Profile[] } & Record<CollKey, El[]>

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

export interface ScValue { ikss_ka: number | null; ip_ka: number | null; ith_ka: number | null }
export interface BusSc {
  island: number
  vn_kv: number
  method: 'iec60909' | 'estimate' | 'none'
  values: Record<string, Record<string, ScValue>>
  earth_ic_a: number | null
  earth_ir_a: number | null
}
export interface ScResult { engine: string; engine_version: string; standard: string; buses: Record<string, BusSc>; issues: Issue[] }
export interface Zone {
  index: number; island: number; vn_kv: number; buses: string[]; design: string
  points: { element: string; mode: string; r_ohm: number | null }[]
  ok: boolean; c0_total_uf: number; c0_assumed: boolean; ic_a: number | null; ir_a: number | null; effective: boolean
}
export interface N1Row {
  element: string; kind: string; name: string; converged: boolean; islanded: boolean; delta_f_hz: number | null
  lost_load_mw: number; min_vm_pu: number | null; min_vm_bus: string | null
  max_loading_percent: number | null; max_loading_element: string | null
  violations: number; grounding_errors: number; severity: number
}
export interface EnvelopeRow {
  bus: string; vn_kv: number; ik_max_ka: number | null; ik_max_case: string; ip_max_ka: number | null
  ik_min_ka: number | null; ik_min_case: string; ratio: number | null; has_estimate: boolean
}
export interface ScenarioSummary {
  id: string; name: string; ran: boolean; converged: boolean; modes: string[]; delta_f_hz: number | null
  p_grid_mw: number | null; losses_mw: number | null; min_vm_pu: number | null; max_vm_pu: number | null
  max_loading_percent: number | null; errors: number; warnings: number; issues: Issue[]
}
export interface BatchResult { scenarios: ScenarioSummary[]; envelope: EnvelopeRow[] }
export interface TypicalValue {
  key: string; group: string; name: string; value: number | null; min: number | null; max: number | null
  unit: string; applies: string; basis: string; grade: string; verified: boolean; note: string
}

type Kpis = Record<string, number | null>
export interface BalanceResult {
  step_min: number; n_steps: number; islanded: boolean
  series: Record<string, number[]>; kpis: Kpis; adequacy: Kpis; issues: Issue[]
}
export interface TsResult {
  engine: string; control: 'open' | 'closed'; step_min: number; n_steps: number; has_detail: boolean
  extremes: Extreme[]
  series: Record<string, (number | null)[]>
  buses: Record<string, { vn_kv: number; vm_min: number | null; vm_max: number | null; vm_mean: number | null; hours_low: number; hours_high: number }>
  branches: Record<string, { kind: string; loading_max: number | null; loading_mean: number | null; hours_over: number; e_loss_mwh: number; tap_min: number | null; tap_max: number | null; tap_operations: number | null }>
  kpis: Kpis; balance: BalanceResult; issues: Issue[]
}
export interface Extreme { key: string; label: string; step: number; value: number; unit: string; state: OpState }
