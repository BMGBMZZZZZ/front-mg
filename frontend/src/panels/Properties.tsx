import { useEffect, useState } from 'react'
import { KINDS } from '../schema'
import type { Field } from '../schema'
import { useStore } from '../store'

/** 数值输入：编辑中保留原始文本，失焦或回车时提交，避免输入小数点时被打断。 */
function NumberInput({ value, nullable, integer, onCommit }: {
  value: number | null; nullable?: boolean; integer?: boolean; onCommit: (v: number | null) => void
}) {
  const [text, setText] = useState(value === null || value === undefined ? '' : String(value))
  useEffect(() => setText(value === null || value === undefined ? '' : String(value)), [value])
  const commit = () => {
    const t = text.trim()
    if (t === '') {
      if (nullable) onCommit(null)
      else setText(String(value))
      return
    }
    const v = Number(t)
    if (!Number.isFinite(v) || (integer && !Number.isInteger(v))) setText(value === null ? '' : String(value))
    else if (v !== value) onCommit(v)
  }
  return (
    <input value={text} inputMode="decimal" placeholder={nullable ? '未给出' : ''}
      onChange={(e) => setText(e.target.value)} onBlur={commit}
      onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()} />
  )
}

function TextInput({ value, onCommit }: { value: string; onCommit: (v: string) => void }) {
  const [text, setText] = useState(value)
  useEffect(() => setText(value), [value])
  return (
    <input value={text} onChange={(e) => setText(e.target.value)} onBlur={() => text !== value && onCommit(text)}
      onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()} />
  )
}

function Row({ label, unit, hint, children }: { label: string; unit?: string; hint?: string; children: React.ReactNode }) {
  return (
    <label className="row" title={hint}>
      <span>{label}{hint && <i className="q">?</i>}</span>
      <div className="ctl">{children}{unit && <em>{unit}</em>}</div>
    </label>
  )
}

function ProjectForm() {
  const meta = useStore((s) => s.model.meta)
  const setMeta = useStore((s) => s.setMeta)
  const counts = useStore((s) => s.model)
  return (
    <>
      <h3>项目定义</h3>
      <Row label="项目名称"><TextInput value={meta.name} onCommit={(name) => setMeta({ name })} /></Row>
      <Row label="标准体系">
        <select value={meta.standard} onChange={(e) => setMeta({ standard: e.target.value as 'CN' | 'IEC' })}>
          <option value="CN">中国（国标/行标）</option>
          <option value="IEC">IEC</option>
        </select>
      </Row>
      <Row label="额定频率" unit="Hz"><NumberInput value={meta.f_hz} onCommit={(v) => setMeta({ f_hz: v ?? 50 })} /></Row>
      <Row label="功率基准 Sb" unit="MVA"><NumberInput value={meta.sn_base_mva} onCommit={(v) => setMeta({ sn_base_mva: v ?? 100 })} /></Row>
      <Row label="负载率上限" unit="%"><NumberInput value={meta.max_loading_percent} onCommit={(v) => setMeta({ max_loading_percent: v ?? 100 })} /></Row>
      <h4>电压偏差限值</h4>
      <table className="mini">
        <thead><tr><th>标称电压 kV</th><th>下限 %</th><th>上限 %</th></tr></thead>
        <tbody>
          {meta.voltage_limits.map((l, i) => {
            const upd = (patch: Partial<typeof l>) =>
              setMeta({ voltage_limits: meta.voltage_limits.map((x, j) => (j === i ? { ...x, ...patch } : x)) })
            return (
              <tr key={i} title={l.basis}>
                <td>{l.vn_min_kv} &lt; Un ≤ {l.vn_max_kv}</td>
                <td><NumberInput value={l.lower_pct} onCommit={(v) => upd({ lower_pct: v ?? l.lower_pct })} /></td>
                <td><NumberInput value={l.upper_pct} onCommit={(v) => upd({ upper_pct: v ?? l.upper_pct })} /></td>
              </tr>
            )
          })}
        </tbody>
      </table>
      <p className="hint">{meta.voltage_limits.map((l) => l.basis).join('；')}</p>
      <p className="hint">
        母线 {counts.buses.length} · 变压器 {counts.trafos.length} · 线路 {counts.lines.length} · 负荷 {counts.loads.length} ·
        电源 {counts.sgens.length + counts.storages.length + counts.syncgens.length}
      </p>
    </>
  )
}

export function Properties() {
  const entry = useStore((s) => (s.selectedId ? s.index[s.selectedId] : undefined))
  const buses = useStore((s) => s.model.buses)
  const profiles = useStore((s) => s.model.profiles)
  const patch = useStore((s) => s.patch)
  const remove = useStore((s) => s.remove)
  if (!entry) return <aside className="props"><ProjectForm /></aside>
  const { kind, el } = entry
  const def = KINDS[kind]
  const set = (key: string, v: unknown) => patch(el.id, { [key]: v })

  const control = (f: Field) => {
    const v = el[f.key]
    switch (f.type) {
      case 'number':
      case 'int':
        return <NumberInput value={v as number | null} nullable={f.nullable} integer={f.type === 'int'} onCommit={(x) => set(f.key, x)} />
      case 'text':
        return <TextInput value={(v as string) ?? ''} onCommit={(x) => set(f.key, x)} />
      case 'bool':
        return <input type="checkbox" checked={!!v} onChange={(e) => set(f.key, e.target.checked)} />
      case 'select':
        return (
          <select value={v as string} onChange={(e) => set(f.key, e.target.value)}>
            {f.options!.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        )
      case 'profile':
        return (
          <select value={(v as string) ?? ''} onChange={(e) => set(f.key, e.target.value || null)}>
            <option value="">（恒定）</option>
            {profiles.map((p) => <option key={p.id} value={p.id}>{p.name || p.id}</option>)}
          </select>
        )
      default:
        return null
    }
  }

  return (
    <aside className="props">
      <h3>{def.label} <code>{el.id}</code></h3>
      <Row label="名称"><TextInput value={el.name} onCommit={(x) => set('name', x)} /></Row>
      <Row label="投运"><input type="checkbox" checked={el.in_service} onChange={(e) => set('in_service', e.target.checked)} /></Row>
      {kind !== 'bus' && (
        <Row label="横向放置"><input type="checkbox" checked={el.rot === 90} onChange={(e) => set('rot', e.target.checked ? 90 : 0)} /></Row>
      )}
      {def.terminals.map((t) => (
        <Row key={t.field} label={t.label}>
          <select value={(el[t.field] as string) ?? ''} onChange={(e) => set(t.field, e.target.value || null)}>
            <option value="">（未接线）</option>
            {buses.map((b) => <option key={b.id} value={b.id}>{b.name || b.id}（{b.vn_kv as number} kV）</option>)}
          </select>
        </Row>
      ))}
      <h4>参数</h4>
      {def.fields.map((f) => <Row key={f.key} label={f.label} unit={f.unit} hint={f.hint}>{control(f)}</Row>)}
      <button className="danger" onClick={() => remove([el.id])}>删除元件</button>
    </aside>
  )
}
