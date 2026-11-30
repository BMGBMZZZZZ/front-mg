// 元件端子到母线的正交连线：落点沿母线滑动，优先直连。
import { memo } from 'react'
import { BaseEdge, Position, useInternalNode } from '@xyflow/react'
import type { EdgeProps } from '@xyflow/react'
import { BUS_H, useStore } from '../store'

const STUB = 14

export const BusEdge = memo(function BusEdge({ id, source, target, sourceX, sourceY, sourcePosition, selected }: EdgeProps) {
  const bus = useInternalNode(target)
  const off = useStore((s) => {
    const el = s.index[source]?.el
    return !el || !el.in_service || s.result?.buses[target]?.energized === false
  })
  if (!bus) return null
  const bx = bus.internals.positionAbsolute.x
  const by = bus.internals.positionAbsolute.y + BUS_H / 2
  const w = bus.measured.width ?? bus.width ?? 100
  const tx = Math.min(Math.max(sourceX, bx + 6), bx + w - 6)
  let path: string
  if (sourcePosition === Position.Left || sourcePosition === Position.Right) {
    // 横向端子：水平引到母线范围内最近点，再垂直落到母线
    path = `M${sourceX},${sourceY} L${tx},${sourceY} L${tx},${by}`
  } else {
    const dir = sourcePosition === Position.Top ? -1 : 1
    if (Math.abs(tx - sourceX) < 0.5 && (by - sourceY) * dir >= 0) {
      path = `M${sourceX},${sourceY} L${tx},${by}`
    } else {
      // 先沿端子方向引出一段，再水平对齐母线，最后垂直落到母线
      const yOut = (by - sourceY) * dir > STUB ? (sourceY + by) / 2 : sourceY + dir * STUB
      path = `M${sourceX},${sourceY} L${sourceX},${yOut} L${tx},${yOut} L${tx},${by}`
    }
  }
  return (
    <>
      <BaseEdge id={id} path={path} style={{ stroke: selected ? 'var(--accent)' : off ? 'var(--dead)' : 'var(--ink)', strokeWidth: selected ? 3 : 2 }} interactionWidth={14} />
      <circle cx={tx} cy={by} r={3.2} fill={off ? 'var(--dead)' : 'var(--ink)'} />
    </>
  )
})

export const edgeTypes = { bus: BusEdge }
