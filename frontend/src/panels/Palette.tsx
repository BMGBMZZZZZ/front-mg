import { useReactFlow } from '@xyflow/react'
import { KIND_LIST, newElement } from '../schema'
import { useStore } from '../store'
import { Symbol } from '../sld/symbols'

export function Palette() {
  const add = useStore((s) => s.add)
  const { screenToFlowPosition } = useReactFlow()
  const place = (kind: (typeof KIND_LIST)[number]['kind']) => {
    const pane = document.querySelector('.react-flow')?.getBoundingClientRect()
    const jitter = Math.round(Math.random() * 6) * 10
    const p = screenToFlowPosition({
      x: (pane?.left ?? 0) + (pane?.width ?? 800) / 2 + jitter,
      y: (pane?.top ?? 0) + (pane?.height ?? 600) / 2 + jitter,
    })
    add(kind, Math.round(p.x / 10) * 10, Math.round(p.y / 10) * 10)
  }
  return (
    <aside className="palette">
      <h3>元件</h3>
      {KIND_LIST.map((def) => (
        <button key={def.kind} onClick={() => place(def.kind)} title={`添加${def.label}`}>
          {def.kind === 'bus'
            ? <svg width="44" height="44"><rect x="4" y="18" width="36" height="8" fill="#1f8a5b" /></svg>
            : <Symbol kind={def.kind} el={newElement(def.kind, '', 0, 0)} />}
          <span>{def.label}</span>
        </button>
      ))}
      <p className="hint">
        拖动端子圆点到母线完成接线。选中后按 Delete 删除。双击开关切换分合。
      </p>
    </aside>
  )
}
