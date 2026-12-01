// 全局状态：规范模型是唯一数据源；React Flow 的节点/连线由模型派生并与之同步。
import { applyEdgeChanges, applyNodeChanges } from '@xyflow/react'
import type { Connection, Edge, EdgeChange, Node, NodeChange } from '@xyflow/react'
import { create } from 'zustand'
import { api } from './api'
import { KINDS, KIND_LIST, SCENARIO_FIELDS, newElement } from './schema'
import type {
  BalanceResult, BatchResult, Capabilities, Profile, TsResult, CollKey, El, Issue, Kind, LoadflowResult, Meta, Model, N1Row, OpState, ScResult,
  TypicalValue, Zone,
} from './types'

export const BUS_H = 8
export const DEVICE = 44

const LAYOUT_KEYS = new Set(['x', 'y', 'width', 'name', 'rot'])

export function emptyModel(): Model {
  return {
    schema_version: '0.2',
    meta: {
      name: '未命名项目', standard: 'CN', f_hz: 50, sn_base_mva: 100, max_loading_percent: 100, notes: '',
      lv_tol_percent: 10, sc_tk_s: 1, ts_step_min: 15, ts_days: null,
      ts_control: { mode: 'open', vv_dead_pu: 0.02, vv_full_pu: 0.06, max_iter: 40, curtail_scope: 'coordinated' },
      ts_store_series: true,
      dispatch: { strategy: 'self_consumption', p_import_max_mw: null, p_export_max_mw: null, soc_min_percent: 10, soc_max_percent: 90, eff_charge: 0.95, eff_discharge: 0.95 },
      grounding: [
        { vn_min_kv: 0, vn_max_kv: 1, mode: 'solid' },
        { vn_min_kv: 1, vn_max_kv: 100, mode: 'isolated' },
        { vn_min_kv: 100, vn_max_kv: 1000, mode: 'solid' },
      ],
      voltage_limits: [
        { vn_min_kv: 0, vn_max_kv: 20, lower_pct: -7, upper_pct: 7, basis: 'GB/T 12325-2008，20 kV 及以下三相' },
        { vn_min_kv: 20, vn_max_kv: 1000, lower_pct: -5, upper_pct: 5, basis: '默认假设（GB/T 12325-2008 仅规定正负偏差绝对值之和 ≤ 10 %）' },
      ],
    },
    buses: [], ext_grids: [], lines: [], trafos: [], loads: [], sgens: [], storages: [], syncgens: [], switches: [],
    grounding_devices: [], compensators: [], scenarios: [], profiles: [],
  }
}

type Index = Record<string, { kind: Kind; el: El }>

function buildIndex(model: Model): Index {
  const index: Index = {}
  for (const def of KIND_LIST) for (const el of model[def.coll]) index[el.id] = { kind: def.kind, el }
  return index
}

function buildNodes(model: Model, prev: Node[] = []): Node[] {
  const old = new Map(prev.map((nd) => [nd.id, nd]))
  const nodes: Node[] = []
  for (const def of KIND_LIST) {
    for (const el of model[def.coll]) {
      const base = old.get(el.id)
      const isBus = def.kind === 'bus'
      nodes.push({
        ...(base ?? {}),
        id: el.id,
        type: isBus ? 'bus' : 'device',
        position: { x: el.x, y: el.y },
        data: { kind: def.kind },
        ...(isBus ? { width: el.width as number, height: BUS_H, zIndex: 0 } : { zIndex: 1 }),
      })
    }
  }
  return nodes
}

function buildEdges(model: Model): Edge[] {
  const busIds = new Set(model.buses.map((b) => b.id))
  const edges: Edge[] = []
  for (const def of KIND_LIST) {
    for (const el of model[def.coll]) {
      for (const t of def.terminals) {
        const bus = el[t.field] as string | null
        if (bus && busIds.has(bus)) {
          edges.push({ id: `${el.id}:${t.field}`, source: el.id, sourceHandle: t.handle, target: bus, targetHandle: 'bar', type: 'bus' })
        }
      }
    }
  }
  return edges
}

function patchModel(model: Model, patches: Map<string, Record<string, unknown>>, index: Index): Model {
  const next = { ...model }
  const touched = new Set<CollKey>()
  for (const id of patches.keys()) if (index[id]) touched.add(KINDS[index[id].kind].coll)
  for (const coll of touched) {
    next[coll] = model[coll].map((el) => (patches.has(el.id) ? { ...el, ...patches.get(el.id) } : el))
  }
  return next
}

function removeFromModel(model: Model, ids: Set<string>): Model {
  const next = { ...model }
  for (const def of KIND_LIST) {
    next[def.coll] = model[def.coll]
      .filter((el) => !ids.has(el.id))
      .map((el) => {
        let out = el
        for (const t of def.terminals) {
          if (ids.has(el[t.field] as string)) out = { ...out, [t.field]: null }
        }
        return out
      })
  }
  return next
}

interface State {
  model: Model
  index: Index
  nodes: Node[]
  edges: Edge[]
  selectedId: string | null
  engines: Capabilities[]
  engine: string
  validation: Issue[]
  result: LoadflowResult | null
  sc: ScResult | null
  zones: Zone[]
  n1: N1Row[] | null
  batch: BatchResult | null
  typical: TypicalValue[]
  balance: BalanceResult | null
  ts: TsResult | null
  tsProgress: number | null
  tsSource: { job?: string; project?: string } | null
  tsDetail: { id: string; values: (number | null)[] } | null
  showSeries: (id: string) => Promise<void>
  view: 'grid' | 'time'
  tab: string
  stale: boolean
  busy: boolean
  status: string
  fitToken: number

  init: () => Promise<void>
  setModel: (model: Model, status?: string) => void
  setMeta: (patch: Partial<Meta>) => void
  patch: (id: string, patch: Record<string, unknown>) => void
  add: (kind: Kind, x: number, y: number) => void
  remove: (ids: string[]) => void
  select: (id: string | null) => void
  onNodesChange: (changes: NodeChange[]) => void
  onEdgesChange: (changes: EdgeChange[]) => void
  onConnect: (c: Connection) => void
  setEngine: (name: string) => void
  runValidate: () => Promise<void>
  runLoadflow: () => Promise<void>
  runShortCircuit: () => Promise<void>
  runN1: () => Promise<void>
  runBatch: () => Promise<void>
  setTab: (tab: string) => void
  setView: (view: 'grid' | 'time') => void
  runBalance: () => Promise<void>
  runTimeseries: () => Promise<void>
  addProfiles: (profiles: Profile[]) => void
  removeProfile: (id: string) => void
  saveScenario: (name: string, overlay?: OpState) => void
  saveScenarios: (items: { name: string; overlay: OpState }[]) => void
  applyScenario: (id: string) => void
  deleteScenario: (id: string) => void
  save: () => Promise<void>
  open: (name: string) => Promise<void>
  loadExample: () => Promise<void>
}

export const useStore = create<State>((set, get) => {
  /** 以新模型替换状态。structural 为真时重建节点与连线；electrical 为真时标记结果过期。 */
  const commit = (model: Model, opts: { structural?: boolean; electrical?: boolean; nodes?: Node[] } = {}) => {
    const s = get()
    set({
      model,
      index: buildIndex(model),
      nodes: opts.structural ? buildNodes(model, opts.nodes ?? s.nodes) : opts.nodes ?? s.nodes,
      edges: opts.structural ? buildEdges(model) : s.edges,
      stale: s.stale || (!!opts.electrical && !!(s.result || s.sc || s.n1 || s.batch || s.balance || s.ts)),
    })
  }

  const guard = async (label: string, fn: () => Promise<void>) => {
    set({ busy: true, status: `${label}…` })
    try {
      await fn()
    } catch (e) {
      set({ status: `${label}失败：${(e as Error).message}` })
    } finally {
      set({ busy: false })
    }
  }

  return {
    model: emptyModel(), index: {}, nodes: [], edges: [], selectedId: null,
    engines: [], engine: 'pandapower', validation: [], result: null, stale: false,
    sc: null, zones: [], n1: null, batch: null, typical: [], tab: 'msg',
    balance: null, ts: null, tsProgress: null, view: 'grid', tsSource: null, tsDetail: null,

    showSeries: async (id) => {
      const src = get().tsSource
      if (!src) return
      try {
        const r = await api.tsSeries(src, id)
        set({ tsDetail: { id, values: r.values } })
      } catch (e) {
        set({ tsDetail: null, status: `读取时序数据失败：${(e as Error).message}` })
      }
    },
    busy: false, status: '就绪', fitToken: 0,

    init: async () => {
      try {
        set({ engines: await api.engines(), typical: await api.typical() })
      } catch (e) {
        set({ status: `无法连接计算服务：${(e as Error).message}` })
        return
      }
      const name = new URLSearchParams(location.search).get('project')
      if (name) await get().open(name)
      else await get().loadExample()
    },

    setModel: (model, status) =>
      set((s) => ({
        model, index: buildIndex(model), nodes: buildNodes(model), edges: buildEdges(model),
        selectedId: null, validation: [], result: null, stale: false, sc: null, zones: [], n1: null, batch: null,
        balance: null, ts: null, tsProgress: null, tsSource: null, tsDetail: null,
        status: status ?? s.status, fitToken: s.fitToken + 1,
      })),

    setMeta: (patch) => commit({ ...get().model, meta: { ...get().model.meta, ...patch } }, { electrical: true }),

    patch: (id, patch) => {
      const { model, index } = get()
      const entry = index[id]
      if (!entry) return
      const keys = Object.keys(patch)
      const terminals = new Set(KINDS[entry.kind].terminals.map((t) => t.field))
      commit(patchModel(model, new Map([[id, patch]]), index), {
        structural: keys.some((k) => terminals.has(k) || k === 'x' || k === 'y' || k === 'width' || k === 'rot'),
        electrical: keys.some((k) => !LAYOUT_KEYS.has(k)),
      })
    },

    add: (kind, x, y) => {
      const { model, index } = get()
      const def = KINDS[kind]
      let i = model[def.coll].length + 1
      while (index[`${def.prefix}${i}`]) i += 1
      const el = newElement(kind, `${def.prefix}${i}`, Math.round(x), Math.round(y))
      commit({ ...model, [def.coll]: [...model[def.coll], el] }, { structural: true, electrical: true })
      get().select(el.id)
    },

    remove: (ids) => {
      commit(removeFromModel(get().model, new Set(ids)), { structural: true, electrical: true })
      if (ids.includes(get().selectedId ?? '')) set({ selectedId: null })
    },

    select: (id) =>
      set((s) => ({
        selectedId: id,
        nodes: s.nodes.map((nd) => (nd.selected === (nd.id === id) ? nd : { ...nd, selected: nd.id === id })),
        edges: s.edges.map((e) => (e.selected ? { ...e, selected: false } : e)),
      })),

    onNodesChange: (changes) => {
      const s = get()
      const nodes = applyNodeChanges(changes, s.nodes)
      const patches = new Map<string, Record<string, unknown>>()
      const removed: string[] = []
      for (const c of changes) {
        if (c.type === 'position' && c.position) {
          patches.set(c.id, { ...patches.get(c.id), x: Math.round(c.position.x), y: Math.round(c.position.y) })
        } else if (c.type === 'dimensions' && c.dimensions && c.setAttributes && s.index[c.id]?.kind === 'bus') {
          patches.set(c.id, { ...patches.get(c.id), width: Math.round(c.dimensions.width) })
        } else if (c.type === 'remove') {
          removed.push(c.id)
        }
      }
      if (removed.length) {
        set({ nodes })
        get().remove(removed)
      } else if (patches.size) {
        commit(patchModel(s.model, patches, s.index), { nodes })
      } else {
        set({ nodes })
      }
      const sel = nodes.filter((nd) => nd.selected)
      const selectedId = sel.length === 1 ? sel[0].id : null
      if (selectedId !== get().selectedId && changes.some((c) => c.type === 'select')) set({ selectedId })
    },

    onEdgesChange: (changes) => {
      const s = get()
      const patches = new Map<string, Record<string, unknown>>()
      for (const c of changes) {
        if (c.type !== 'remove') continue
        const cut = c.id.lastIndexOf(':')
        const [id, field] = [c.id.slice(0, cut), c.id.slice(cut + 1)]
        if (s.index[id]) patches.set(id, { ...patches.get(id), [field]: null })
      }
      if (patches.size) commit(patchModel(s.model, patches, s.index), { structural: true, electrical: true })
      else set({ edges: applyEdgeChanges(changes, s.edges) })
    },

    onConnect: (c) => {
      const s = get()
      // 允许从任一端起拖：找出哪一端是母线
      const [dev, bus, handle] =
        s.index[c.target]?.kind === 'bus' ? [c.source, c.target, c.sourceHandle] : [c.target, c.source, c.targetHandle]
      const entry = s.index[dev]
      if (!entry || entry.kind === 'bus' || s.index[bus]?.kind !== 'bus') return
      const t = KINDS[entry.kind].terminals.find((x) => x.handle === handle)
      if (t) get().patch(dev, { [t.field]: bus })
    },

    setEngine: (engine) => set({ engine }),

    runValidate: () =>
      guard('校验', async () => {
        const validation = await api.validate(get().model)
        const errors = validation.filter((i) => i.severity === 'error').length
        set({ validation, status: errors ? `校验发现 ${errors} 个错误` : '校验通过' })
      }),

    runLoadflow: () =>
      guard('潮流计算', async () => {
        const { model, engine } = get()
        const r = await api.loadflow(model, engine)
        if (!r.ran || !r.result) {
          set({ validation: r.validation, result: null, stale: false, status: '模型存在错误，未计算' })
          return
        }
        set({
          validation: r.validation, result: r.result, stale: false,
          status: r.result.converged
            ? `潮流收敛（${r.result.engine} ${r.result.engine_version}）`
            : '潮流未全部收敛，见提示信息',
        })
      }),

    runShortCircuit: () =>
      guard('短路计算', async () => {
        const { model, engine } = get()
        const r = await api.shortcircuit(model, engine)
        if (!r.ran || !r.result) {
          set({ validation: r.validation, sc: null, status: '模型存在错误，未计算' })
          return
        }
        set({ validation: r.validation, sc: r.result, zones: r.zones, stale: false, tab: 'sc', status: `短路计算完成（${r.result.standard}）` })
      }),

    runN1: () =>
      guard('N-1 校验', async () => {
        const { model, engine } = get()
        const r = await api.n1(model, engine)
        const bad = r.rows.filter((x) => x.severity > 0).length
        set({ n1: r.rows, stale: false, tab: 'n1', status: `N-1 完成：${r.rows.length} 个开断，${bad} 个有问题` })
      }),

    runBatch: () =>
      guard('批量计算', async () => {
        const { model, engine } = get()
        const batch = await api.batch(model, engine)
        set({ batch, stale: false, tab: 'batch', status: `批量计算完成：${batch.scenarios.length} 个运行方式` })
      }),

    setTab: (tab) => set({ tab }),
    setView: (view) => set({ view }),

    runBalance: () =>
      guard('电力电量平衡', async () => {
        const balance = await api.balance(get().model)
        set({ balance, ts: null, stale: false, status: `平衡计算完成：${balance.n_steps} 步，${balance.islanded ? '孤岛' : '并网'}方式` })
      }),

    runTimeseries: () =>
      guard('时序潮流', async () => {
        const { job } = await api.timeseries(get().model, get().model.meta.name)
        set({ tsProgress: 0 })
        try {
          for (;;) {
            await new Promise((r) => setTimeout(r, 400))
            const j = await api.job(job)
            set({ tsProgress: j.progress })
            if (j.status === 'failed') throw new Error(j.error ?? '任务失败')
            if (j.status === 'done' && j.result) {
              const k = j.result.kpis
              set({
                ts: j.result, balance: j.result.balance, stale: false, tsSource: { job }, tsDetail: null,
                status: `时序潮流完成（${j.result.control === 'closed' ? '闭环' : '开环'}）：${j.result.n_steps} 步，电压越限 ${k.hours_v_violation} h，过载 ${k.hours_overload} h，不收敛 ${k.failed_steps} 步`,
              })
              return
            }
          }
        } finally {
          set({ tsProgress: null })
        }
      }),

    addProfiles: (profiles) => {
      const { model } = get()
      const taken = new Set(model.profiles.map((p) => p.id))
      const fresh = profiles.map((p) => {
        let id = p.id
        for (let i = 2; taken.has(id); i += 1) id = `${p.id}_${i}`
        taken.add(id)
        return { ...p, id }
      })
      commit({ ...model, profiles: [...model.profiles, ...fresh] })
      set({ status: `已添加 ${fresh.length} 条曲线` })
    },

    removeProfile: (id) => {
      const { model } = get()
      const strip = (els: El[]) => els.map((e) => (e.profile === id ? { ...e, profile: null } : e))
      commit({ ...model, profiles: model.profiles.filter((p) => p.id !== id), loads: strip(model.loads), sgens: strip(model.sgens) },
        { electrical: true })
    },

    saveScenario: (name, overlay) => get().saveScenarios([{ name, overlay: overlay ?? {} }]),

    // 以当前全部运行量为底，叠加 overlay 后存为运行方式；同名则更新
    saveScenarios: (items) => {
      const { model } = get()
      let scenarios = model.scenarios
      for (const { name, overlay } of items) {
        const state: OpState = {}
        for (const def of KIND_LIST) {
          for (const el of model[def.coll]) {
            const over = Object.fromEntries(Object.entries(overlay[el.id] ?? {}).filter(([f]) => SCENARIO_FIELDS.includes(f) && f in el))
            state[el.id] = { ...Object.fromEntries(SCENARIO_FIELDS.filter((f) => f in el).map((f) => [f, el[f]])), ...over }
          }
        }
        const existing = scenarios.find((s) => s.name === name)
        let i = scenarios.length + 1
        while (scenarios.some((s) => s.id === `S${i}`)) i += 1
        scenarios = existing
          ? scenarios.map((s) => (s === existing ? { ...s, state } : s))
          : [...scenarios, { id: `S${i}`, name, state }]
      }
      commit({ ...model, scenarios })
      set({ status: items.length === 1 ? `已保存运行方式"${items[0].name}"` : `已保存 ${items.length} 个运行方式，可到"网架与计算"点击"批量"` })
    },

    applyScenario: (id) => {
      const { model } = get()
      const sc = model.scenarios.find((s) => s.id === id)
      if (!sc) return
      const next = { ...model }
      for (const def of KIND_LIST) {
        next[def.coll] = model[def.coll].map((el) => {
          const st = sc.state[el.id]
          if (!st) return el
          const patch = Object.fromEntries(Object.entries(st).filter(([f]) => SCENARIO_FIELDS.includes(f) && f in el))
          return { ...el, ...patch }
        })
      }
      commit(next, { structural: true, electrical: true })
      set({ status: `已套用运行方式"${sc.name}"` })
    },

    deleteScenario: (id) => {
      const { model } = get()
      commit({ ...model, scenarios: model.scenarios.filter((s) => s.id !== id) })
    },

    save: () =>
      guard('保存', async () => {
        const { model } = get()
        await api.saveProject(model.meta.name, model)
        set({ status: `已保存工程"${model.meta.name}"` })
      }),

    open: (name) =>
      guard('打开', async () => {
        get().setModel(await api.loadProject(name), `已打开工程"${name}"`)
        // 载入上次落盘的时序结果（没有则忽略）
        const saved = await api.savedTimeseries(name).catch(() => null)
        if (saved) set({ ts: saved, balance: saved.balance, tsSource: { project: name }, status: `已打开工程"${name}"，并载入上次保存的时序结果` })
      }),

    loadExample: () =>
      guard('载入示例', async () => {
        get().setModel(await api.example('demo_110kv'), '已载入示例')
      }),
  }
})

