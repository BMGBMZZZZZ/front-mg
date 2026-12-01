// 元件类型的界面元数据：集合名、端子、属性表单字段、新建默认值。
import type { CollKey, El, Kind } from './types'

export interface Field {
  key: string
  label: string
  unit?: string
  type: 'number' | 'int' | 'text' | 'bool' | 'select' | 'bus' | 'profile'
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

const NEU = [{ value: 'solid', label: '直接接地' }, { value: 'isolated', label: '不接地' }, { value: 'resistance', label: '电阻接地' }, { value: 'resonant', label: '消弧线圈' }]

export const KINDS: Record<Kind, KindDef> = {
  bus: {
    kind: 'bus', coll: 'buses', label: '母线', prefix: 'B', terminals: [],
    fields: [
      n('vn_kv', '标称电压', 'kV'),
      { key: 'kind', label: '类型', type: 'select', options: [{ value: 'busbar', label: '母线' }, { value: 'node', label: '连接点' }] },
    ],
    defaults: { vn_kv: 10, kind: 'busbar', width: 240 },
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
      n('x0x_max', 'X0/X1（最大方式）', '', { nullable: true, hint: '单相短路用；缺省按 1 假设' }),
      n('r0x0_max', 'R0/X0（最大方式）', '', { nullable: true }),
      n('x0x_min', 'X0/X1（最小方式）', '', { nullable: true }),
      n('r0x0_min', 'R0/X0（最小方式）', '', { nullable: true }),
    ],
    defaults: { bus: null, vm_pu: 1, va_deg: 0, sk_max_mva: null, sk_min_mva: null, rx_max: null, rx_min: null, x0x_max: null, r0x0_max: null, x0x_min: null, r0x0_min: null },
  },
  line: {
    kind: 'line', coll: 'lines', label: '线路/电缆', prefix: 'L',
    terminals: [{ field: 'from_bus', handle: 't', label: '首端母线' }, { field: 'to_bus', handle: 'b', label: '末端母线' }],
    fields: [
      n('length_km', '长度', 'km'), n('r_ohm_per_km', '电阻 r', 'Ω/km'), n('x_ohm_per_km', '电抗 x', 'Ω/km'),
      n('c_nf_per_km', '电容 c', 'nF/km'), n('max_i_ka', '载流量', 'kA'),
      { key: 'parallel', label: '并联回数', type: 'int' },
      n('r0_ohm_per_km', '零序电阻 r0', 'Ω/km', { nullable: true, hint: '单相短路用' }),
      n('x0_ohm_per_km', '零序电抗 x0', 'Ω/km', { nullable: true }),
      n('c0_nf_per_km', '零序电容 c0', 'nF/km', { nullable: true, hint: '接地电容电流用；缺省以正序电容代替' }),
      n('endtemp_degree', '短路终了温度', '℃', { hint: '最小短路电流计算用' }),
    ],
    defaults: { from_bus: null, to_bus: null, length_km: 1, r_ohm_per_km: 0.125, x_ohm_per_km: 0.08, c_nf_per_km: 300, max_i_ka: 0.4, parallel: 1, r0_ohm_per_km: null, x0_ohm_per_km: null, c0_nf_per_km: null, endtemp_degree: 160 },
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
      { key: 'hv_neutral', label: '高压侧中性点', type: 'select', options: NEU, hint: '仅 YN 联结有效；可随运行方式变化' },
      { key: 'lv_neutral', label: '低压侧中性点', type: 'select', options: NEU, hint: '仅 yn/zn 联结有效' },
      n('neutral_r_ohm', '中性点电阻', 'Ω', { nullable: true }),
      n('vk0_percent', '零序短路阻抗', '%', { nullable: true, hint: '缺省取 uk' }),
      n('mag0_percent', '零序励磁阻抗比', '%'),
      { key: 'oltc', label: '有载调压', type: 'bool', hint: '时序闭环控制中自动调档，控制低压侧母线电压' },
      n('oltc_vm_pu', '调压整定值', 'pu'),
      n('oltc_band_pu', '调压死区 ±', 'pu', { hint: '应大于半个分接头级差' }),
    ],
    defaults: { hv_bus: null, lv_bus: null, sn_mva: 2, vn_hv_kv: 10.5, vn_lv_kv: 0.4, vk_percent: 6, vkr_percent: 1, pfe_kw: 0, i0_percent: 0, vector_group: 'Dyn11', tap_side: 'hv', tap_pos: 0, tap_neutral: 0, tap_min: 0, tap_max: 0, tap_step_percent: 0, hv_neutral: 'solid', lv_neutral: 'solid', neutral_r_ohm: null, vk0_percent: null, vkr0_percent: null, mag0_percent: 100, si0_hv_partial: 0.9, oltc: false, oltc_vm_pu: 1, oltc_band_pu: 0.015 },
  },
  load: {
    kind: 'load', coll: 'loads', label: '负荷', prefix: 'LD',
    terminals: [{ field: 'bus', handle: 't', label: '接入母线' }],
    fields: [n('p_mw', '有功', 'MW'), n('q_mvar', '无功', 'Mvar'),
      { key: 'profile', label: '时序曲线', type: 'profile', hint: '各时刻功率 = 设定值 × 曲线值，功率因数不变' }],
    defaults: { bus: null, p_mw: 1, q_mvar: 0.3, profile: null },
  },
  sgen: {
    kind: 'sgen', coll: 'sgens', label: '跟网型电源', prefix: 'PV',
    terminals: [{ field: 'bus', handle: 't', label: '接入母线' }],
    fields: [
      { key: 'kind', label: '类型', type: 'select', options: [{ value: 'pv', label: '光伏' }, { value: 'wind', label: '风电' }, { value: 'other', label: '其他' }] },
      n('p_mw', '有功出力', 'MW'), n('q_mvar', '无功出力', 'Mvar'), n('sn_mva', '额定容量', 'MVA'),
      n('k_fault', '故障电流倍数', '', { nullable: true, hint: '厂家数据，短路计算用' }),
      { key: 'profile', label: '时序曲线', type: 'profile', hint: '各时刻可发功率 = 有功出力设定值 × 曲线值' },
      { key: 'q_mode', label: '无功控制', type: 'select', options: [{ value: 'fixed', label: '定无功' }, { value: 'volt_var', label: '无功-电压下垂 Q(U)' }], hint: '时序闭环控制中生效' },
      n('q_max_pct', '无功上限', '% Sn', { hint: '33 % 约对应功率因数 0.95' }),
      { key: 'curtail_on_ov', label: '过电压限发', type: 'bool', hint: '并网母线电压超上限时降低有功；时序闭环控制中生效' },
    ],
    defaults: { bus: null, kind: 'pv', p_mw: 1, q_mvar: 0, sn_mva: 1.2, k_fault: null, profile: null, q_mode: 'fixed', q_max_pct: 33, curtail_on_ov: false },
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
      { key: 'q_mode', label: '无功控制', type: 'select', options: [{ value: 'fixed', label: '定无功' }, { value: 'volt_var', label: '无功-电压下垂 Q(U)' }], hint: '仅跟网型；时序闭环控制中生效' },
      n('q_max_pct', '无功上限', '% Sn', { hint: '33 % 约对应功率因数 0.95' }),
    ],
    defaults: { bus: null, control: 'gfl', p_mw: 0, q_mvar: 0, sn_mva: 1, e_mwh: 2, soc_percent: 50, vm_pu: 1, droop_percent: 1, k_fault: null, q_mode: 'fixed', q_max_pct: 33 },
  },
  syncgen: {
    kind: 'syncgen', coll: 'syncgens', label: '同步发电机', prefix: 'G',
    terminals: [{ field: 'bus', handle: 't', label: '接入母线' }],
    fields: [n('p_mw', '有功设定', 'MW'), n('vm_pu', '电压设定', 'pu'), n('sn_mva', '额定容量', 'MVA'), n('droop_percent', '调差系数', '%'),
      n('xdss_pu', '超瞬态电抗 xd″', 'pu'), n('cos_phi', '额定功率因数', '')],
    defaults: { bus: null, p_mw: 0, vm_pu: 1, sn_mva: 2, droop_percent: 4, xdss_pu: 0.2, rdss_ohm: 0, cos_phi: 0.8 },
  },
  switch: {
    kind: 'switch', coll: 'switches', label: '开关', prefix: 'QF',
    terminals: [{ field: 'bus_a', handle: 't', label: '母线 A' }, { field: 'bus_b', handle: 'b', label: '母线 B' }],
    fields: [
      { key: 'closed', label: '合闸', type: 'bool' },
      { key: 'type', label: '类型', type: 'select', options: [{ value: 'CB', label: '断路器' }, { value: 'DS', label: '隔离开关' }, { value: 'LBS', label: '负荷开关' }] },
      n('ik_break_ka', '额定开断电流', 'kA', { nullable: true, hint: '短路计算后自动校核' }),
      n('ip_make_ka', '额定关合电流（峰值）', 'kA', { nullable: true }),
    ],
    defaults: { bus_a: null, bus_b: null, closed: true, type: 'CB', ik_break_ka: null, ip_make_ka: null },
  },
  comp: {
    kind: 'comp', coll: 'compensators', label: '无功补偿', prefix: 'C',
    terminals: [{ field: 'bus', handle: 't', label: '接入母线' }],
    fields: [
      { key: 'kind', label: '类型', type: 'select', options: [{ value: 'capacitor', label: '电容器组' }, { value: 'reactor', label: '电抗器组' }, { value: 'svg', label: 'SVG' }] },
      n('q_mvar', '每组容量 / SVG 容量 ±', 'Mvar'),
      { key: 'steps_max', label: '总组数', type: 'int', hint: '电容器/电抗器' },
      { key: 'steps_on', label: '已投组数', type: 'int', hint: '运行量，可随运行方式变化' },
      { key: 'auto', label: '自动投切', type: 'bool', hint: '电容器/电抗器；时序闭环控制中按母线电压投切' },
      n('vm_low_pu', '投切电压下限', 'pu', { hint: '低于则投电容或切电抗' }),
      n('vm_high_pu', '投切电压上限', 'pu', { hint: '高于则切电容或投电抗' }),
      n('vm_pu', 'SVG 电压整定值', 'pu', { hint: 'SVG 在全部潮流计算中按定电压、受容量限制处理' }),
    ],
    defaults: { bus: null, kind: 'capacitor', q_mvar: 1, steps_max: 4, steps_on: 0, auto: false, vm_low_pu: 0.97, vm_high_pu: 1.05, vm_pu: 1 },
  },
  grounding: {
    kind: 'grounding', coll: 'grounding_devices', label: '接地装置', prefix: 'GD',
    terminals: [{ field: 'bus', handle: 't', label: '接入母线' }],
    fields: [
      { key: 'mode', label: '方式', type: 'select', options: [{ value: 'resistance', label: '接地变 + 电阻' }, { value: 'resonant', label: '接地变 + 消弧线圈' }] },
      n('r_ohm', '接地电阻', 'Ω', { nullable: true }),
    ],
    defaults: { bus: null, mode: 'resistance', r_ohm: 10 },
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

// 运行方式可覆盖的字段，与后端 SCENARIO_FIELDS 一致
export const SCENARIO_FIELDS = ['in_service', 'closed', 'p_mw', 'q_mvar', 'tap_pos', 'vm_pu', 'hv_neutral', 'lv_neutral', 'control', 'steps_on']
