// 元件类型的界面元数据：集合名、端子、属性表单字段、新建默认值。
import type { CollKey, El, Kind } from './types'

export interface Field {
  key: string
  label: string
  unit?: string
  type: 'number' | 'int' | 'text' | 'bool' | 'select' | 'bus'
  options?: { value: string; label: string }[]
  nullable?: boolean
  hint?: string
}

export interface Terminal {
  field: string
  handle: 't' | 'b'
  label: string
}

export interface KindDef {
  kind: Kind
  coll: CollKey
  label: string
  prefix: string
  terminals: Terminal[]
  fields: Field[]
  defaults: Record<string, unknown>
}

const n = (key: string, label: string, unit?: string, extra: Partial<Field> = {}): Field =>
  ({ key, label, unit, type: 'number', ...extra })

export const KINDS: Record<Kind, KindDef> = {
  bus: {
    kind: 'bus', coll: 'buses', label: '母线', prefix: 'B', terminals: [],
    fields: [n('vn_kv', '标称电压', 'kV')],
    defaults: { vn_kv: 10, width: 240 },
  },
  ext_grid: {
    kind: 'ext_grid', coll: 'ext_grids', label: '外部电网', prefix: 'GRID',
    terminals: [{ field: 'bus', handle: 'b', label: '接入母线' }],
    fields: [
      n('vm_pu', '电压设定', 'pu'), n('va_deg', '相角', '°'),
      n('sk_max_mva', '最大方式短路容量', 'MVA', { nullable: true }),
      n('sk_min_mva', '最小方式短路容量', 'MVA', { nullable: true, hint: '保护灵敏度校验用，不可默认等于最大方式' }),
      n('rx_max', 'R/X（最大方式）', '', { nullable: true }),
      n('rx_min', 'R/X（最小方式）', '', { nullable: true }),
    ],
    defaults: { bus: null, vm_pu: 1, va_deg: 0, sk_max_mva: null, sk_min_mva: null, rx_max: null, rx_min: null },
  },
  line: {
    kind: 'line', coll: 'lines', label: '线路/电缆', prefix: 'L',
    terminals: [{ field: 'from_bus', handle: 't', label: '首端母线' }, { field: 'to_bus', handle: 'b', label: '末端母线' }],
    fields: [
      n('length_km', '长度', 'km'), n('r_ohm_per_km', '电阻 r', 'Ω/km'), n('x_ohm_per_km', '电抗 x', 'Ω/km'),
      n('c_nf_per_km', '电容 c', 'nF/km'), n('max_i_ka', '载流量', 'kA'),
      { key: 'parallel', label: '并联回数', type: 'int' },
    ],
    defaults: { from_bus: null, to_bus: null, length_km: 1, r_ohm_per_km: 0.125, x_ohm_per_km: 0.08, c_nf_per_km: 300, max_i_ka: 0.4, parallel: 1 },
  },
  trafo: {
    kind: 'trafo', coll: 'trafos', label: '双绕组变压器', prefix: 'T',
    terminals: [{ field: 'hv_bus', handle: 't', label: '高压侧母线' }, { field: 'lv_bus', handle: 'b', label: '低压侧母线' }],
    fields: [
      n('sn_mva', '额定容量', 'MVA'), n('vn_hv_kv', '高压侧额定电压', 'kV'), n('vn_lv_kv', '低压侧额定电压', 'kV'),
      n('vk_percent', '短路阻抗 uk', '%'), n('vkr_percent', '电阻分量 ukr', '%'),
      n('pfe_kw', '空载损耗', 'kW'), n('i0_percent', '空载电流', '%'),
      { key: 'vector_group', label: '联结组', type: 'text' },
      { key: 'tap_side', label: '分接头侧', type: 'select', options: [{ value: 'hv', label: '高压侧' }, { value: 'lv', label: '低压侧' }] },
      { key: 'tap_pos', label: '分接头档位', type: 'int' },
      { key: 'tap_min', label: '最低档', type: 'int' }, { key: 'tap_max', label: '最高档', type: 'int' },
      n('tap_step_percent', '每档调压', '%', { hint: '为 0 表示无分接头' }),
    ],
    defaults: { hv_bus: null, lv_bus: null, sn_mva: 2, vn_hv_kv: 10.5, vn_lv_kv: 0.4, vk_percent: 6, vkr_percent: 1, pfe_kw: 0, i0_percent: 0, vector_group: 'Dyn11', tap_side: 'hv', tap_pos: 0, tap_neutral: 0, tap_min: 0, tap_max: 0, tap_step_percent: 0 },
  },
  load: {
    kind: 'load', coll: 'loads', label: '负荷', prefix: 'LD',
    terminals: [{ field: 'bus', handle: 't', label: '接入母线' }],
    fields: [n('p_mw', '有功', 'MW'), n('q_mvar', '无功', 'Mvar')],
    defaults: { bus: null, p_mw: 1, q_mvar: 0.3 },
  },
  sgen: {
    kind: 'sgen', coll: 'sgens', label: '跟网型电源', prefix: 'PV',
    terminals: [{ field: 'bus', handle: 't', label: '接入母线' }],
    fields: [
      { key: 'kind', label: '类型', type: 'select', options: [{ value: 'pv', label: '光伏' }, { value: 'wind', label: '风电' }, { value: 'other', label: '其他' }] },
      n('p_mw', '有功出力', 'MW'), n('q_mvar', '无功出力', 'Mvar'), n('sn_mva', '额定容量', 'MVA'),
      n('k_fault', '故障电流倍数', '', { nullable: true, hint: '厂家数据，短路计算用' }),
    ],
    defaults: { bus: null, kind: 'pv', p_mw: 1, q_mvar: 0, sn_mva: 1.2, k_fault: null },
  },
  storage: {
    kind: 'storage', coll: 'storages', label: '储能', prefix: 'ESS',
    terminals: [{ field: 'bus', handle: 't', label: '接入母线' }],
    fields: [
      { key: 'control', label: '控制方式', type: 'select', options: [{ value: 'gfl', label: '跟网型' }, { value: 'gfm', label: '构网型' }] },
      n('p_mw', '有功设定', 'MW', { hint: '正为放电，负为充电；构网孤岛时为下垂设定值' }),
      n('q_mvar', '无功设定', 'Mvar', { hint: '仅跟网型' }),
      n('sn_mva', '额定容量', 'MVA'), n('e_mwh', '额定能量', 'MWh'), n('soc_percent', 'SOC', '%'),
      n('vm_pu', '电压设定', 'pu', { hint: '仅构网型' }),
      n('droop_percent', '有功-频率下垂', '%', { hint: '额定功率对应的频率偏差' }),
      n('k_fault', '限流倍数', '', { nullable: true, hint: '厂家数据，短路计算用' }),
    ],
    defaults: { bus: null, control: 'gfl', p_mw: 0, q_mvar: 0, sn_mva: 1, e_mwh: 2, soc_percent: 50, vm_pu: 1, droop_percent: 1, k_fault: null },
  },
  syncgen: {
    kind: 'syncgen', coll: 'syncgens', label: '同步发电机', prefix: 'G',
    terminals: [{ field: 'bus', handle: 't', label: '接入母线' }],
    fields: [n('p_mw', '有功设定', 'MW'), n('vm_pu', '电压设定', 'pu'), n('sn_mva', '额定容量', 'MVA'), n('droop_percent', '调差系数', '%')],
    defaults: { bus: null, p_mw: 0, vm_pu: 1, sn_mva: 2, droop_percent: 4 },
  },
  switch: {
    kind: 'switch', coll: 'switches', label: '开关', prefix: 'QF',
    terminals: [{ field: 'bus_a', handle: 't', label: '母线 A' }, { field: 'bus_b', handle: 'b', label: '母线 B' }],
    fields: [{ key: 'closed', label: '合闸', type: 'bool' }],
    defaults: { bus_a: null, bus_b: null, closed: true },
  },
}

export const KIND_LIST = Object.values(KINDS)
export const COLL_TO_KIND = Object.fromEntries(KIND_LIST.map((k) => [k.coll, k.kind])) as Record<CollKey, Kind>

export function newElement(kind: Kind, id: string, x: number, y: number): El {
  const def = KINDS[kind]
  return { id, name: `${def.label} ${id}`, in_service: true, x, y, rot: 0, ...structuredClone(def.defaults) }
}

export function vnColor(vn: number): string {
  if (vn >= 200) return '#7b3fa8'
  if (vn >= 100) return '#d1343f'
  if (vn >= 30) return '#c99a00'
  if (vn >= 3) return '#1f8a5b'
  return '#2b6cb0'
}

export const fmt = (v: number | null | undefined, d = 2): string =>
  v === null || v === undefined || Number.isNaN(v) ? '–' : v.toFixed(d)
