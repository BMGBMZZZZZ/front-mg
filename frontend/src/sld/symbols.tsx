// 44 × 44 的电气符号，端子位于上、下边中点。
import type { El, Kind } from '../types'

const S = { fill: 'none', stroke: 'currentColor', strokeWidth: 2 } as const

export function Symbol({ kind, el }: { kind: Kind; el: El }) {
  const text = (t: string, size = 13) => (
    <text x="22" y="26.5" textAnchor="middle" fontSize={size} fontWeight="600" fill="currentColor" stroke="none">{t}</text>
  )
  let body: React.ReactNode
  switch (kind) {
    case 'ext_grid':
      body = (
        <>
          <rect x="6" y="2" width="32" height="30" {...S} />
          <path d="M6 12 L16 2 M6 22 L26 2 M6 32 L36 2 M16 32 L38 10 M26 32 L38 20" {...S} strokeWidth={1.2} />
          <line x1="22" y1="32" x2="22" y2="44" {...S} />
        </>
      )
      break
    case 'load':
      body = (
        <>
          <line x1="22" y1="0" x2="22" y2="24" {...S} />
          <path d="M12 22 L32 22 L22 40 Z" fill="currentColor" stroke="none" />
        </>
      )
      break
    case 'sgen':
      body = (
        <>
          <line x1="22" y1="0" x2="22" y2="10" {...S} />
          <rect x="6" y="10" width="32" height="30" rx="3" {...S} />
          {text(el.kind === 'wind' ? 'WT' : 'PV', 12)}
        </>
      )
      break
    case 'storage':
      body = (
        <>
          <line x1="22" y1="0" x2="22" y2="10" {...S} />
          <rect x="6" y="10" width="32" height="30" rx="3" {...S} strokeDasharray={el.control === 'gfm' ? undefined : '5 3'} />
          <path d="M14 20 H30 M17 25 H27 M14 30 H30 M17 35 H27" {...S} strokeWidth={1.6} />
        </>
      )
      break
    case 'syncgen':
      body = (
        <>
          <line x1="22" y1="0" x2="22" y2="10" {...S} />
          <circle cx="22" cy="26" r="15" {...S} />
          {text('G')}
        </>
      )
      break
    case 'trafo':
      body = (
        <>
          <line x1="22" y1="0" x2="22" y2="5" {...S} />
          <circle cx="22" cy="16" r="11" {...S} />
          <circle cx="22" cy="28" r="11" {...S} />
          <line x1="22" y1="39" x2="22" y2="44" {...S} />
        </>
      )
      break
    case 'line':
      body = (
        <>
          <line x1="22" y1="0" x2="22" y2="10" {...S} />
          <rect x="15" y="10" width="14" height="24" {...S} />
          <line x1="22" y1="34" x2="22" y2="44" {...S} />
        </>
      )
      break
    case 'switch':
      body = (
        <>
          <line x1="22" y1="0" x2="22" y2="13" {...S} />
          {(el.type ?? 'CB') === 'CB'
            ? <rect x="13" y="13" width="18" height="18" {...S} fill={el.closed ? 'currentColor' : 'var(--panel)'} />
            : (
              <>
                <line x1="22" y1="13" x2="22" y2="31" stroke="var(--bg)" strokeWidth={4} />
                <line x1="22" y1="31" x2={el.closed ? 22 : 33} y2="13" {...S} />
                <line x1="17" y1="13" x2="27" y2="13" {...S} />
                {el.type === 'LBS' && <circle cx="22" cy="31" r="3" fill="currentColor" />}
              </>
            )}
          <line x1="22" y1="31" x2="22" y2="44" {...S} />
        </>
      )
      break
    case 'comp':
      body = el.kind === 'svg' ? (
        <>
          <line x1="22" y1="0" x2="22" y2="10" {...S} />
          <rect x="6" y="10" width="32" height="30" rx="3" {...S} />
          {text('SVG', 11)}
        </>
      ) : el.kind === 'reactor' ? (
        <>
          <line x1="22" y1="0" x2="22" y2="10" {...S} />
          <path d="M22 10 a6 5 0 0 1 0 10 a6 5 0 0 1 0 10 a6 5 0 0 1 0 10" {...S} />
          <path d="M14 42 H30" {...S} />
        </>
      ) : (
        <>
          <line x1="22" y1="0" x2="22" y2="18" {...S} />
          <path d="M10 18 H34 M10 25 H34 M22 25 V36 M14 36 H30 M17 40 H27" {...S} />
        </>
      )
      break
    case 'grounding':
      body = (
        <>
          <line x1="22" y1="0" x2="22" y2="8" {...S} />
          <rect x="15" y="8" width="14" height="18" {...S} strokeDasharray={el.mode === 'resonant' ? '3 2' : undefined} />
          <path d="M22 26 V32 M12 32 H32 M15 36 H29 M19 40 H25" {...S} />
        </>
      )
      break
    default:
      body = null
  }
  return <svg width="44" height="44" viewBox="0 0 44 44">{body}</svg>
}
