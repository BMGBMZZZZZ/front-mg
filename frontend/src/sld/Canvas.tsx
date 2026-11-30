import { useEffect } from 'react'
import { Background, BackgroundVariant, Controls, MiniMap, ReactFlow, useReactFlow } from '@xyflow/react'
import { vnColor } from '../schema'
import { BUS_H, DEVICE, useStore } from '../store'
import { edgeTypes } from './BusEdge'
import { nodeTypes } from './nodes'

export function Canvas() {
  const nodes = useStore((s) => s.nodes)
  const edges = useStore((s) => s.edges)
  const onNodesChange = useStore((s) => s.onNodesChange)
  const onEdgesChange = useStore((s) => s.onEdgesChange)
  const onConnect = useStore((s) => s.onConnect)
  const select = useStore((s) => s.select)
  const fitToken = useStore((s) => s.fitToken)
  const { fitBounds } = useReactFlow()

  // 按模型坐标计算范围后缩放，不依赖节点是否已渲染测量（画布只渲染可见元素）
  useEffect(() => {
    if (!fitToken) return
    const els = Object.values(useStore.getState().index)
    if (!els.length) return
    let [x0, y0, x1, y1] = [Infinity, Infinity, -Infinity, -Infinity]
    for (const { kind, el } of els) {
      const w = kind === 'bus' ? (el.width as number) : DEVICE + 150
      const h = kind === 'bus' ? BUS_H : DEVICE
      x0 = Math.min(x0, el.x); y0 = Math.min(y0, el.y - 20)
      x1 = Math.max(x1, el.x + w); y1 = Math.max(y1, el.y + h)
    }
    requestAnimationFrame(() => void fitBounds({ x: x0, y: y0, width: x1 - x0, height: y1 - y0 }, { padding: 0.08 }))
  }, [fitToken, fitBounds])

  return (
    <ReactFlow
      nodes={nodes}
      edges={edges}
      nodeTypes={nodeTypes}
      edgeTypes={edgeTypes}
      onNodesChange={onNodesChange}
      onEdgesChange={onEdgesChange}
      onConnect={onConnect}
      onPaneClick={() => select(null)}
      isValidConnection={(c) => {
        const idx = useStore.getState().index
        return (idx[c.target]?.kind === 'bus') !== (idx[c.source]?.kind === 'bus')
      }}
      deleteKeyCode={['Backspace', 'Delete']}
      snapToGrid
      snapGrid={[10, 10]}
      minZoom={0.05}
      maxZoom={3}
      onlyRenderVisibleElements
      proOptions={{ hideAttribution: true }}
    >
      <Background variant={BackgroundVariant.Dots} gap={20} size={1} color="var(--grid)" />
      <Controls showInteractive={false} />
      <MiniMap
        pannable
        zoomable
        nodeColor={(nd) => {
          const e = useStore.getState().index[nd.id]
          return e?.kind === 'bus' ? vnColor(e.el.vn_kv as number) : '#9aa4b2'
        }}
      />
    </ReactFlow>
  )
}
