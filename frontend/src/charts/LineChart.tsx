// 轻量时序折线图：单一纵轴、2px 线、细网格、图例、十字线与多序列读数。
import { useEffect, useMemo, useRef, useState } from 'react'

export interface Series {
  name: string
  color: string
  values: (number | null)[]
}

// 分类色按固定顺序取用（已用 dataviz 校验脚本验证）
export const C = { blue: '#257de0', orange: '#f47230', aqua: '#00b894', yellow: '#f2a600', magenta: '#ee7fac' }

const M = { l: 52, r: 14, t: 8, b: 24 }
const MAX_BUCKETS = 1000

function niceTicks(lo: number, hi: number, count = 5): number[] {
  if (!(hi > lo)) return [lo]
  const raw = (hi - lo) / count
  const mag = 10 ** Math.floor(Math.log10(raw))
  const step = [1, 2, 2.5, 5, 10].map((k) => k * mag).find((s) => s >= raw) ?? raw
  const out: number[] = []
  for (let v = Math.ceil(lo / step) * step; v <= hi + step * 1e-9; v += step) out.push(Math.abs(v) < step * 1e-9 ? 0 : v)
  return out
}

const num = (v: number, unit: string) => {
  const a = Math.abs(v)
  return `${v.toFixed(a >= 100 ? 1 : a >= 1 ? 2 : 3)} ${unit}`
}

export function LineChart({ title, unit, series, stepMin, height = 170, zeroBased = false }: {
  title: string; unit: string; series: Series[]; stepMin: number; height?: number; zeroBased?: boolean
}) {
  const box = useRef<HTMLDivElement>(null)
  const [w, setW] = useState(600)
  const [hover, setHover] = useState<number | null>(null)
  useEffect(() => {
    if (!box.current) return
    const ro = new ResizeObserver((e) => setW(Math.max(240, e[0].contentRect.width)))
    ro.observe(box.current)
    return () => ro.disconnect()
  }, [])

  const n = Math.max(0, ...series.map((s) => s.values.length))
  const pw = w - M.l - M.r
  const ph = height - M.t - M.b

  const { lo, hi } = useMemo(() => {
    let a = Infinity
    let b = -Infinity
    for (const s of series) for (const v of s.values) if (v !== null) { if (v < a) a = v; if (v > b) b = v }
    if (!Number.isFinite(a)) return { lo: 0, hi: 1 }
    if (zeroBased) { a = Math.min(a, 0); b = Math.max(b, 0) }
    if (b - a < 1e-9) { a -= 0.5; b += 0.5 }
    const pad = (b - a) * 0.06
    return { lo: zeroBased && a === 0 ? 0 : a - pad, hi: b + pad }
  }, [series, zeroBased])

  const x = (i: number) => M.l + (n > 1 ? (i / (n - 1)) * pw : pw / 2)
  const y = (v: number) => M.t + (1 - (v - lo) / (hi - lo)) * ph

  // 点数多时按桶取最小/最大值，保住尖峰
  const paths = useMemo(() => series.map((s) => {
    const per = Math.max(1, Math.ceil(n / MAX_BUCKETS))
    let d = ''
    let pen = false
    for (let i = 0; i < s.values.length; i += per) {
      let a = Infinity
      let b = -Infinity
      for (let j = i; j < Math.min(i + per, s.values.length); j += 1) {
        const v = s.values[j]
        if (v !== null) { if (v < a) a = v; if (v > b) b = v }
      }
      if (!Number.isFinite(a)) { pen = false; continue }
      const px = x(i + (per - 1) / 2).toFixed(1)
      d += `${pen ? 'L' : 'M'}${px},${y(a).toFixed(1)}`
      if (b !== a) d += `L${px},${y(b).toFixed(1)}`
      pen = true
    }
    return d
  }), [series, n, w, lo, hi]) // eslint-disable-line react-hooks/exhaustive-deps

  const yt = niceTicks(lo, hi, 4)
  const hours = (n * stepMin) / 60
  const xStepH = hours <= 48 ? 6 : hours <= 24 * 14 ? 24 : hours <= 24 * 90 ? 24 * 7 : 24 * 30
  const xt: number[] = []
  for (let h = 0; h <= hours + 1e-9; h += xStepH) if (hours <= 48 || h < hours - 1e-9) xt.push(h)
  const xLabel = (h: number) => (hours <= 48 ? `${h % 24}:00` : `第 ${Math.round(h / 24) + 1} 天`)
  const timeAt = (i: number) => {
    const m = i * stepMin
    const hh = String(Math.floor(m / 60) % 24).padStart(2, '0')
    const mm = String(m % 60).padStart(2, '0')
    return hours <= 24 ? `${hh}:${mm}` : `第 ${Math.floor(m / 1440) + 1} 天 ${hh}:${mm}`
  }

  const onMove = (e: React.PointerEvent) => {
    const r = e.currentTarget.getBoundingClientRect()
    const f = (e.clientX - r.left - M.l) / pw
    setHover(n > 0 && f >= -0.02 && f <= 1.02 ? Math.min(n - 1, Math.max(0, Math.round(f * (n - 1)))) : null)
  }

  return (
    <figure className="chart" ref={box}>
      <figcaption>
        <b>{title}</b> <span className="muted">{unit}</span>
        {series.length > 1 && (
          <span className="legend">
            {series.map((s) => <span key={s.name}><i style={{ background: s.color }} />{s.name}</span>)}
          </span>
        )}
      </figcaption>
      <div className="plot" style={{ height }}>
        <svg width={w} height={height} onPointerMove={onMove} onPointerLeave={() => setHover(null)}>
          {yt.map((v) => (
            <g key={v}>
              <line x1={M.l} x2={w - M.r} y1={y(v)} y2={y(v)} stroke={v === 0 ? '#c2c2c2' : '#e7e7e7'} />
              <text x={M.l - 6} y={y(v) + 3.5} textAnchor="end" className="tick">{Number(v.toPrecision(6))}</text>
            </g>
          ))}
          {xt.map((h) => (
            <text key={h} x={M.l + (h / hours) * pw} y={height - 7} textAnchor="middle" className="tick">{xLabel(h)}</text>
          ))}
          <line x1={M.l} x2={w - M.r} y1={M.t + ph} y2={M.t + ph} stroke="#c2c2c2" />
          {paths.map((d, i) => (
            <path key={series[i].name} d={d} fill="none" stroke={series[i].color} strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
          ))}
          {hover !== null && (
            <>
              <line x1={x(hover)} x2={x(hover)} y1={M.t} y2={M.t + ph} stroke="#666" strokeWidth={1} />
              {series.map((s) => {
                const v = s.values[hover]
                return v === null || v === undefined ? null
                  : <circle key={s.name} cx={x(hover)} cy={y(v)} r={4} fill={s.color} stroke="#fff" strokeWidth={2} />
              })}
            </>
          )}
        </svg>
        {hover !== null && (
          <div className="tip" style={x(hover) > w / 2 ? { right: w - x(hover) + 10 } : { left: x(hover) + 10 }}>
            <div className="muted">{timeAt(hover)}</div>
            {series.map((s) => {
              const v = s.values[hover]
              return (
                <div key={s.name}>
                  <i style={{ background: s.color }} />
                  <b>{v === null || v === undefined ? '–' : num(v, unit)}</b> <span className="muted">{s.name}</span>
                </div>
              )
            })}
          </div>
        )}
      </div>
    </figure>
  )
}

export function Spark({ values, color }: { values: number[]; color: string }) {
  const n = values.length
  if (!n) return null
  const per = Math.max(1, Math.ceil(n / 96))
  const pts: number[] = []
  for (let i = 0; i < n; i += per) pts.push(Math.max(...values.slice(i, i + per)))
  const hi = Math.max(...pts, 1e-9)
  const d = pts.map((v, i) => `${i ? 'L' : 'M'}${((i / Math.max(1, pts.length - 1)) * 118 + 1).toFixed(1)},${(23 - (v / hi) * 21).toFixed(1)}`).join('')
  return <svg width="120" height="24"><path d={d} fill="none" stroke={color} strokeWidth={1.5} /></svg>
}
