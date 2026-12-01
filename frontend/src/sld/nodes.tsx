import { memo, useEffect, useRef } from 'react'
import { Handle, NodeResizer, Position, useUpdateNodeInternals } from '@xyflow/react'
import type { NodeProps } from '@xyflow/react'
import { KINDS, fmt, vnColor } from '../schema'
import { BUS_H, useStore } from '../store'
import type { Kind } from '../types'
import { Symbol } from './symbols'

export const BusNode = memo(function BusNode({ id, selected }: NodeProps) {
  const el = useStore((s) => s.index[id]?.el)
  const res = useStore((s) => s.result?.buses[id])
  const sc = useStore((s) => s.sc?.buses[id])
  const stale = useStore((s) => s.stale)
  if (!el) return null
  const vn = el.vn_kv as number
  const dead = !el.in_service || (res && !res.energized)
  return (
    <div className={`bus ${selected ? 'selected' : ''}`} style={{ height: BUS_H, background: dead ? 'var(--dead)' : vnColor(vn) }}>
      <NodeResizer isVisible={selected} minWidth={el.kind === 'node' ? 14 : 60} minHeight={BUS_H} maxHeight={BUS_H} lineClassName="bus-resize-line" handleClassName="bus-resize-handle" />
      <Handle id="bar" type="target" position={Position.Top} className="bus-handle" />
      <div className="bus-label">
        <b>{el.name || el.id}</b> <span className="muted">{vn} kV</span>
      </div>
      {res?.energized && (
        <div className={`bus-result ${res.violation ? 'bad' : ''} ${stale ? 'stale' : ''}`}>
          {fmt(res.vm_pu, 4)} pu ∠{fmt(res.va_deg, 2)}° · {fmt(res.v_kv, vn < 1 ? 3 : 2)} kV
        </div>
      )}
      {res && !res.energized && <div className={`bus-result bad ${stale ? 'stale' : ''}`}>失电</div>}
      {sc?.values['3ph']?.max?.ikss_ka != null && (
        <div className={`bus-sc ${stale ? 'stale' : ''}`}>
          Ik″ {fmt(sc.values['3ph'].max.ikss_ka)} kA{sc.method === 'estimate' ? '（估算）' : ''}
        </div>
      )}
    </div>
  )
})

function setpoint(kind: Kind, el: Record<string, unknown>): string {
  const p = el.p_mw as number
  const q = el.q_mvar as number
  switch (kind) {
    case 'load': return `${p} MW / ${q} Mvar`
    case 'sgen': return `${p} MW，${el.sn_mva} MVA`
    case 'storage': return `${el.control === 'gfm' ? '构网' : '跟网'} ${el.sn_mva} MVA`
    case 'syncgen': return `${el.sn_mva} MVA`
    case 'trafo': return `${el.sn_mva} MVA ${el.vn_hv_kv}/${el.vn_lv_kv} kV`
    case 'line': return `${el.length_km} km${(el.parallel as number) > 1 ? ` × ${el.parallel}` : ''}`
    case 'switch': return el.closed ? '合' : '分'
    case 'ext_grid': return el.sk_max_mva ? `Sk″ ${el.sk_max_mva} MVA` : ''
    case 'comp': return el.kind === 'svg' ? `±${el.q_mvar} Mvar，${el.vm_pu} pu` : `${el.steps_on}/${el.steps_max} 组 × ${el.q_mvar} Mvar`
    case 'grounding': return el.mode === 'resonant' ? '消弧线圈' : `电阻 ${el.r_ohm ?? '–'} Ω`
    default: return ''
  }
}

export const DeviceNode = memo(function DeviceNode({ id, selected }: NodeProps) {
  const entry = useStore((s) => s.index[id])
  const inj = useStore((s) => s.result?.injections[id])
  const br = useStore((s) => s.result?.branches[id])
  const stale = useStore((s) => s.stale)
  const patch = useStore((s) => s.patch)
  const updateInternals = useUpdateNodeInternals()
  const rot = entry?.el.rot ?? 0
  const lastRot = useRef(rot)
  useEffect(() => {
    // 端子位置随方向变化，需重新测量；挂载时不触发，否则大图会逐节点重排
    if (lastRot.current !== rot) {
      lastRot.current = rot
      updateInternals(id)
    }
  }, [id, rot, updateInternals])
  if (!entry) return null
  const { kind, el } = entry
  const side = { t: rot ? Position.Left : Position.Top, b: rot ? Position.Right : Position.Bottom }
  const def = KINDS[kind]
  const off = !el.in_service
  const open = kind === 'switch' && !el.closed
  const color = off ? 'var(--dead)' : kind === 'switch' ? (open ? 'var(--ok)' : 'var(--closed)') : 'var(--ink)'

  let result: React.ReactNode = null
  if (br?.energized) {
    result = (
      <span className={br.violation ? 'bad' : ''}>
        负载率 {fmt(br.loading_percent, 1)} %<br />{fmt(br.p_from_mw)} MW / {fmt(br.q_from_mvar)} Mvar
      </span>
    )
  } else if (inj?.energized) {
    result = (
      <span className={(inj.s_loading_percent ?? 0) > 100 ? 'bad' : ''}>
        {fmt(inj.p_mw)} MW / {fmt(inj.q_mvar)} Mvar
      </span>
    )
  } else if ((br || inj) && kind !== 'switch') {
    result = <span className="bad">未带电</span>
  }

  return (
    <div
      className={`device ${selected ? 'selected' : ''}`}
      style={{ color }}
      onDoubleClick={kind === 'switch' ? () => patch(id, { closed: !el.closed }) : undefined}
      title={kind === 'switch' ? '双击切换分合' : undefined}
    >
      <div className={rot ? 'rot90' : ''}><Symbol kind={kind} el={el} /></div>
      {def.terminals.map((t) => (
        <Handle key={t.handle} id={t.handle} type="source" position={side[t.handle]}
          className={`term ${el[t.field] ? 'connected' : 'open'}`} />
      ))}
      <div className={`device-label ${rot ? 'above' : ''}`}>
        <b>{el.name || el.id}</b>
        <span className="muted">{setpoint(kind, el)}</span>
        {result && <span className={`res ${stale ? 'stale' : ''}`}>{result}</span>}
      </div>
    </div>
  )
})

export const nodeTypes = { bus: BusNode, device: DeviceNode }
