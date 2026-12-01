// 平衡与时序：曲线管理、调度参数、电力电量平衡（M2）与时序潮流（M5）结果。
import { useRef, useState } from 'react'
import { api } from '../api'
import { C, LineChart, Spark } from '../charts/LineChart'
import { fmt } from '../schema'
import { useStore } from '../store'
import type { Dispatch, Extreme, Profile } from '../types'

const KIND_CN = { load: '负荷', pv: '光伏', wind: '风电', other: '其他' } as const

/** 解析 CSV：自动识别分隔符与表头，返回数值列（非数值列如时间列被忽略）。 */
export function parseCsv(text: string): { name: string; values: number[] }[] {
  const lines = text.replace(/^﻿/, '').split(/\r?\n/).filter((l) => l.trim() !== '')
  if (!lines.length) return []
  const delim = [',', ';', '\t'].map((d) => [d, lines[0].split(d).length] as const).sort((a, b) => b[1] - a[1])[0][0]
  const rows = lines.map((l) => l.split(delim).map((c) => c.trim().replace(/^"|"$/g, '')))
  const isNum = (c: string) => c !== '' && Number.isFinite(Number(c))
  const header = rows[0].some((c) => !isNum(c)) && rows.length > 1 && rows[1].some(isNum)
  const body = header ? rows.slice(1) : rows
  const out: { name: string; values: number[] }[] = []
  for (let j = 0; j < rows[0].length; j += 1) {
    const col = body.map((r) => r[j] ?? '')
    if (col.filter(isNum).length < col.length * 0.9) continue
    out.push({ name: header ? rows[0][j] || `列 ${j + 1}` : `列 ${j + 1}`, values: col.map((c) => (isNum(c) ? Number(c) : 0)) })
  }
  return out
}

function NumField({ label, unit, value, nullable, hint, placeholder = '不限', onCommit }: {
  label: string; unit?: string; value: number | null; nullable?: boolean; hint?: string; placeholder?: string
  onCommit: (v: number | null) => void
}) {
  const [text, setText] = useState<string | null>(null)
  const shown = text ?? (value === null ? '' : String(value))
  const commit = () => {
    if (text === null) return
    const t = text.trim()
    setText(null)
    if (t === '') { if (nullable) onCommit(null); return }
    const v = Number(t)
    if (Number.isFinite(v)) onCommit(v)
  }
  return (
    <label className="row" title={hint}>
      <span>{label}</span>
      <div className="ctl">
        <input value={shown} placeholder={nullable ? placeholder : ''} inputMode="decimal" onChange={(e) => setText(e.target.value)}
          onBlur={commit} onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()} />
        {unit && <em>{unit}</em>}
      </div>
    </label>
  )
}

function Tile({ label, value, unit, bad, note }: { label: string; value: string; unit?: string; bad?: boolean; note?: string }) {
  return (
    <div className="tile" title={note}>
      <div className="muted">{label}</div>
      <div className={`big ${bad ? 'bad' : ''}`}>{value}<small> {unit}</small></div>
    </div>
  )
}

export function TimeView() {
  const s = useStore()
  const { meta, profiles } = s.model
  const d = meta.dispatch
  const setD = (patch: Partial<Dispatch>) => s.setMeta({ dispatch: { ...d, ...patch } })
  const file = useRef<HTMLInputElement>(null)
  const [pending, setPending] = useState<{ file: string; cols: { name: string; values: number[] }[] } | null>(null)
  const [imp, setImp] = useState<{ step: 15 | 60; kind: Profile['kind']; normalize: boolean }>({ step: 15, kind: 'load', normalize: true })
  const usage = (id: string) => [...s.model.loads, ...s.model.sgens].filter((e) => e.profile === id).length

  const onFile = async (f: File | undefined) => {
    if (!f) return
    const cols = parseCsv(await f.text())
    if (!cols.length) { useStore.setState({ status: `${f.name} 中没有找到数值列` }); return }
    setPending({ file: f.name, cols })
  }
  const doImport = () => {
    if (!pending) return
    const base = pending.file.replace(/\.[^.]+$/, '')
    s.addProfiles(pending.cols.map((c, i) => {
      const peak = Math.max(...c.values.map(Math.abs))
      const k = imp.normalize && peak > 0 ? 1 / peak : 1
      return {
        id: `P_${base}_${i + 1}`.replace(/[^\w一-鿿]/g, '_'), name: `${base} / ${c.name}`, kind: imp.kind, step_min: imp.step,
        values: c.values.map((v) => Number((v * k).toFixed(5))),
        note: imp.normalize ? `由 ${pending.file} 导入，已按最大值 ${peak} 归一化` : `由 ${pending.file} 导入，未归一化`,
      }
    }))
    setPending(null)
  }

  const b = s.balance
  const ts = s.ts
  const k = b?.kpis
  const tk = ts?.kpis
  const name = (id: string) => s.index[id]?.el.name || id
  const issues = [...(b?.issues ?? []), ...(ts?.issues ?? [])]
  const perDay = (24 * 60) / meta.ts_step_min
  const tapKeys = ts ? Object.keys(ts.series).filter((x) => x.startsWith('tap:')) : []
  const capKeys = ts ? Object.keys(ts.series).filter((x) => x.startsWith('cap:')) : []
  const det = s.tsDetail
  const pick = (id: string) => (ts?.has_detail && s.tsSource ? { className: `pick ${det?.id === id ? 'sel' : ''}`, onClick: () => void s.showSeries(id) } : {})
  // 同一时步的多个极值合并成一个运行方式
  const groups = (() => {
    if (!ts) return []
    const m = new Map<number, Extreme[]>()
    for (const x of ts.extremes) m.set(x.step, [...(m.get(x.step) ?? []), x])
    return [...m.entries()].sort((a, b) => a[0] - b[0]).map(([step, items]) => {
      const min = step * ts.step_min
      const time = `第 ${Math.floor(min / 1440) + 1} 天 ${String(Math.floor(min / 60) % 24).padStart(2, '0')}:${String(min % 60).padStart(2, '0')}`
      return { step, items, time, state: items[0].state, name: `时序-${items.map((x) => x.label).join('+')}（${time}）` }
    })
  })()

  return (
    <div className="timeview">
      <aside className="tv-side">
        <h3>时序曲线</h3>
        <div className="btns">
          <button onClick={() => file.current?.click()}>导入 CSV</button>
          <button onClick={async () => s.addProfiles(await api.typicalProfiles(meta.ts_step_min))}>添加典型曲线</button>
          <input ref={file} type="file" accept=".csv,.txt" hidden onChange={(e) => { void onFile(e.target.files?.[0]); e.target.value = '' }} />
        </div>
        {pending && (
          <div className="import">
            <b>{pending.file}</b>：识别到 {pending.cols.length} 列，每列 {pending.cols[0].values.length} 点
            <label className="row"><span>步长</span>
              <select value={imp.step} onChange={(e) => setImp({ ...imp, step: Number(e.target.value) as 15 | 60 })}>
                <option value={15}>15 分钟</option><option value={60}>1 小时</option>
              </select>
            </label>
            <label className="row"><span>类型</span>
              <select value={imp.kind} onChange={(e) => setImp({ ...imp, kind: e.target.value as Profile['kind'] })}>
                {Object.entries(KIND_CN).map(([v, l]) => <option key={v} value={v}>{l}</option>)}
              </select>
            </label>
            <label className="row" title="曲线值是相对元件功率设定值的倍数。原始数据若是 MW 或 kW，应归一化"><span>按最大值归一化</span>
              <input type="checkbox" checked={imp.normalize} onChange={(e) => setImp({ ...imp, normalize: e.target.checked })} />
            </label>
            <div className="btns"><button className="primary" onClick={doImport}>导入</button><button onClick={() => setPending(null)}>取消</button></div>
          </div>
        )}
        {profiles.length === 0 && <p className="hint">还没有曲线。每列一条曲线，时间列会被忽略；长度不足仿真时长时循环使用。</p>}
        <ul className="profiles">
          {profiles.map((p) => (
            <li key={p.id} title={p.note}>
              <div><b>{p.name || p.id}</b><button className="x" title="删除曲线" onClick={() => s.removeProfile(p.id)}>×</button></div>
              <Spark values={p.values} color={p.kind === 'load' ? C.blue : C.orange} />
              <span className="muted">{KIND_CN[p.kind]} · {p.step_min} min · {p.values.length} 点 · {usage(p.id)} 个元件引用</span>
            </li>
          ))}
        </ul>
        <p className="hint">在"网架与计算"里选中负荷或电源，在属性中指定时序曲线。</p>

        <h3>仿真设置</h3>
        <label className="row"><span>步长</span>
          <div className="ctl">
            <select value={meta.ts_step_min} onChange={(e) => s.setMeta({ ts_step_min: Number(e.target.value) as 15 | 60 })}>
              <option value={15}>15 分钟</option><option value={60}>1 小时</option>
            </select>
          </div>
        </label>
        <NumField label="仿真天数" unit="天" value={meta.ts_days} nullable placeholder="自动" hint="空则取被引用曲线中最长者的长度"
          onCommit={(v) => s.setMeta({ ts_days: v === null ? null : Math.max(1, Math.round(v)) })} />

        <h3>调度策略（铜板平衡）</h3>
        <label className="row"><span>储能策略</span>
          <div className="ctl">
            <select value={d.strategy} onChange={(e) => setD({ strategy: e.target.value as Dispatch['strategy'] })}>
              <option value="self_consumption">自发自用优先</option><option value="idle">储能不动作</option>
            </select>
          </div>
        </label>
        <NumField label="下网功率上限" unit="MW" value={d.p_import_max_mw} nullable onCommit={(v) => setD({ p_import_max_mw: v })} />
        <NumField label="上网功率上限" unit="MW" value={d.p_export_max_mw} nullable hint="填 0 表示防逆流" onCommit={(v) => setD({ p_export_max_mw: v })} />
        <NumField label="SOC 下限" unit="%" value={d.soc_min_percent} onCommit={(v) => setD({ soc_min_percent: v ?? 10 })} />
        <NumField label="SOC 上限" unit="%" value={d.soc_max_percent} onCommit={(v) => setD({ soc_max_percent: v ?? 90 })} />
        <NumField label="充电效率" value={d.eff_charge} onCommit={(v) => setD({ eff_charge: v ?? 0.95 })} />
        <NumField label="放电效率" value={d.eff_discharge} onCommit={(v) => setD({ eff_discharge: v ?? 0.95 })} />

        <h3>时序潮流控制</h3>
        <label className="row" title="闭环时，元件属性中启用的有载调压、无功-电压下垂、过电压限发才生效"><span>控制方式</span>
          <div className="ctl">
            <select value={meta.ts_control.mode} onChange={(e) => s.setMeta({ ts_control: { ...meta.ts_control, mode: e.target.value as 'open' | 'closed' } })}>
              <option value="open">开环回放</option><option value="closed">闭环（就地控制）</option>
            </select>
          </div>
        </label>
        {meta.ts_control.mode === 'closed' && (
          <>
            <NumField label="Q(U) 死区 ±" unit="pu" value={meta.ts_control.vv_dead_pu} hint="电压偏差小于该值时无功为零"
              onCommit={(v) => s.setMeta({ ts_control: { ...meta.ts_control, vv_dead_pu: v ?? 0.02 } })} />
            <NumField label="Q(U) 满发偏差" unit="pu" value={meta.ts_control.vv_full_pu} hint="电压偏差达到该值时无功到上限"
              onCommit={(v) => s.setMeta({ ts_control: { ...meta.ts_control, vv_full_pu: v ?? 0.06 } })} />
            <label className="row" title="就地：各电源只看自身母线电压。协调：对越限最严重母线灵敏度显著的电源等比例限发"><span>限发方式</span>
              <div className="ctl">
                <select value={meta.ts_control.curtail_scope}
                  onChange={(e) => s.setMeta({ ts_control: { ...meta.ts_control, curtail_scope: e.target.value as 'local' | 'coordinated' } })}>
                  <option value="coordinated">协调（按灵敏度）</option><option value="local">就地</option>
                </select>
              </div>
            </label>
            <p className="hint">
              已启用：有载调压 {s.model.trafos.filter((t) => t.oltc).length} 台 ·
              自动投切补偿 {s.model.compensators.filter((c) => c.auto && c.kind !== 'svg').length} 台 ·
              Q(U) {[...s.model.sgens, ...s.model.storages].filter((e) => e.q_mode === 'volt_var').length} 台 ·
              过电压限发 {s.model.sgens.filter((e) => e.curtail_on_ov).length} 台。在"网架与计算"的元件属性中开关。
            </p>
          </>
        )}

        <div className="btns run">
          <button className="primary" disabled={s.busy} onClick={() => void s.runBalance()}>运行平衡</button>
          <button className="primary" disabled={s.busy} onClick={() => void s.runTimeseries()}
            title={`全年 15 分钟步长（35040 步）约需十几分钟。当前每日 ${perDay} 步`}>运行时序潮流</button>
        </div>
        {s.tsProgress !== null && (
          <div className="progress"><div style={{ width: `${(s.tsProgress * 100).toFixed(1)}%` }} /><span>{(s.tsProgress * 100).toFixed(0)} %</span></div>
        )}
      </aside>

      <section className={`tv-main ${s.stale ? 'stale-soft' : ''}`}>
        {s.stale && <p className="stale-flag">模型已修改，结果已过期，请重新计算</p>}
        {!b && <p className="empty">尚无结果。"运行平衡"只做铜板模型的电力电量平衡；"运行时序潮流"在此基础上逐步求解潮流，检验电压、负载率和网损。</p>}
        {b && k && (
          <>
            <h3>电力电量平衡 <span className="muted">铜板模型 · {b.islanded ? '孤岛' : '并网'}方式 · {fmt(k.hours, 0)} h · {b.n_steps} 步</span></h3>
            <div className="tiles">
              <Tile label="用电量" value={fmt(k.e_load_mwh, 1)} unit="MWh" />
              <Tile label="可发电量" value={fmt(k.e_gen_avail_mwh, 1)} unit="MWh" />
              <Tile label="下网电量" value={fmt(k.e_import_mwh, 1)} unit="MWh" />
              <Tile label="上网电量" value={fmt(k.e_export_mwh, 1)} unit="MWh" />
              <Tile label="弃电量" value={fmt(k.e_curtailed_mwh, 1)} unit="MWh" note={`弃电率 ${fmt(k.curtail_pct, 1)} %`} />
              <Tile label="缺电量" value={fmt(k.e_unmet_mwh, 2)} unit="MWh" bad={(k.e_unmet_mwh ?? 0) > 1e-9} />
              <Tile label="自发自用率" value={fmt(k.self_consumption_pct, 1)} unit="%" note="（实发电量 − 上网电量）/ 实发电量" />
              <Tile label="自给率" value={fmt(k.self_sufficiency_pct, 1)} unit="%" note="（用电量 − 下网电量 − 缺电量）/ 用电量" />
              <Tile label="最大负荷" value={fmt(k.p_load_max_mw)} unit="MW" />
              <Tile label="最大下网 / 上网" value={`${fmt(k.p_import_max_mw, 1)} / ${fmt(k.p_export_max_mw, 1)}`} unit="MW" />
              <Tile label="储能等效循环" value={fmt(k.storage_cycles)} unit="次" note="放电电量 / 额定能量" />
              <Tile label="孤岛容量裕度" value={fmt(b.adequacy.island_margin_mw, 1)} unit="MW" bad={(b.adequacy.island_margin_mw ?? 0) < 0}
                note="构网源额定容量合计 − 最大负荷；未计光伏出力与无功需求" />
            </div>
            <LineChart title="功率平衡" unit="MW" stepMin={b.step_min} height={220} zeroBased series={[
              { name: '负荷', color: C.blue, values: b.series.load },
              { name: '实发', color: C.orange, values: b.series.gen_used },
              { name: '储能（放电为正）', color: C.aqua, values: b.series.storage },
              { name: '下网（上网为负）', color: C.yellow, values: b.series.grid },
            ]} />
            <div className="two">
              <LineChart title="储能 SOC" unit="%" stepMin={b.step_min} series={[{ name: 'SOC', color: C.aqua, values: b.series.soc }]} zeroBased />
              <LineChart title="弃电与缺电" unit="MW" stepMin={b.step_min} zeroBased series={[
                { name: '弃电', color: C.blue, values: b.series.curtailed }, { name: '缺电', color: C.orange, values: b.series.unmet },
              ]} />
            </div>
          </>
        )}
        {ts && tk && (
          <>
            <h3>时序潮流 <span className="muted">{ts.control === 'closed' ? '闭环（就地控制）' : '开环回放'} · {ts.engine}</span></h3>
            <div className="tiles">
              <Tile label="电压越限时长" value={fmt(tk.hours_v_violation, 2)} unit="h" bad={(tk.hours_v_violation ?? 0) > 0} />
              <Tile label="过载时长" value={fmt(tk.hours_overload, 2)} unit="h" bad={(tk.hours_overload ?? 0) > 0} />
              <Tile label="不收敛步数" value={fmt(tk.failed_steps, 0)} unit="步" bad={(tk.failed_steps ?? 0) > 0} />
              <Tile label="电压范围" value={`${fmt(tk.vm_min, 3)} ~ ${fmt(tk.vm_max, 3)}`} unit="pu" />
              <Tile label="最大负载率" value={fmt(tk.loading_max, 1)} unit="%" />
              <Tile label="网损电量" value={fmt(tk.e_loss_mwh)} unit="MWh" note={`占用电量 ${fmt(tk.loss_pct_of_load)} %`} />
              <Tile label="下网电量偏差" value={fmt(tk.e_import_dev_mwh)} unit="MWh" note="时序潮流 − 铜板平衡；差值主要是网损" />
              {ts.control === 'closed' && (
                <>
                  <Tile label="分接头动作" value={fmt(tk.tap_operations, 0)} unit="次" />
                  <Tile label="补偿投切" value={fmt(tk.cap_operations, 0)} unit="次" />
                  <Tile label="网络限发电量" value={fmt(tk.e_net_curtailed_mwh)} unit="MWh" note="过电压限发减少的发电量，不含铜板平衡中的弃电" />
                  <Tile label="控制未稳定" value={fmt(tk.ctrl_unsettled_steps, 0)} unit="步" bad={(tk.ctrl_unsettled_steps ?? 0) > 0} />
                </>
              )}
              {tk.delta_f_min !== null && <Tile label="孤岛频率偏差范围" value={`${fmt(tk.delta_f_min, 3)} ~ ${fmt(tk.delta_f_max, 3)}`} unit="Hz" />}
            </div>
            <div className="two">
              <LineChart title="全网电压范围" unit="pu" stepMin={ts.step_min} series={[
                { name: '最高', color: C.blue, values: ts.series.vm_max }, { name: '最低', color: C.orange, values: ts.series.vm_min },
              ]} />
              <LineChart title="最大支路负载率" unit="%" stepMin={ts.step_min} zeroBased series={[{ name: '负载率', color: C.blue, values: ts.series.loading_max }]} />
            </div>
            <div className="two">
              <LineChart title="并网点功率" unit="MW / Mvar" stepMin={ts.step_min} zeroBased series={[
                { name: '有功（下网为正）', color: C.blue, values: ts.series.grid_p }, { name: '无功', color: C.orange, values: ts.series.grid_q },
              ]} />
              <LineChart title="网损" unit="MW" stepMin={ts.step_min} zeroBased series={[{ name: '网损', color: C.blue, values: ts.series.losses }]} />
            </div>
            {ts.control === 'closed' && (
              <div className="two">
                {capKeys.length > 0 && (
                  <LineChart title="补偿已投组数" unit="组" stepMin={ts.step_min} zeroBased series={capKeys.slice(0, 5).map((key, i) => (
                    { name: name(key.slice(4)), color: Object.values(C)[i], values: ts.series[key] }
                  ))} />
                )}
                {tapKeys.length > 0 && (
                  <LineChart title="分接头档位" unit="档" stepMin={ts.step_min} series={tapKeys.slice(0, 5).map((key, i) => (
                    { name: name(key.slice(4)), color: Object.values(C)[i], values: ts.series[key] }
                  ))} />
                )}
                <LineChart title="网络限发功率" unit="MW" stepMin={ts.step_min} zeroBased series={[{ name: '限发', color: C.blue, values: ts.series.net_curtail }]} />
              </div>
            )}
            <h3>极值时刻 <span className="muted">存为运行方式后，可在"网架与计算"用"批量"做潮流和短路</span></h3>
            <table>
              <thead><tr><th>类别</th><th>时刻</th><th>数值</th><th><button onClick={() => s.saveScenarios(groups.map((g) => ({ name: g.name, overlay: g.state })))}>全部存为运行方式</button></th></tr></thead>
              <tbody>
                {groups.map((g) => (
                  <tr key={g.step}>
                    <td>{g.items.map((x) => x.label).join('、')}</td><td>{g.time}</td>
                    <td className="num">{g.items.map((x) => `${fmt(x.value, x.unit === 'pu' ? 4 : 2)} ${x.unit}`).join('；')}</td>
                    <td><button onClick={() => s.saveScenario(g.name, g.state)}>存为运行方式</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
            {ts.has_detail && s.tsSource && (
              <h3>逐元件统计 <span className="muted">点击母线或支路所在行，查看它的全时段曲线</span></h3>
            )}
            {det && (
              <LineChart title={name(det.id)} unit={ts.buses[det.id] ? 'pu' : '%'} stepMin={ts.step_min} zeroBased={!ts.buses[det.id]}
                series={[{ name: ts.buses[det.id] ? '电压' : '负载率', color: C.blue, values: det.values }]} />
            )}
            <div className="two tables">
              <table>
                <thead><tr><th>母线</th><th>Un kV</th><th>最低 pu</th><th>最高 pu</th><th>平均 pu</th><th>偏低 h</th><th>偏高 h</th></tr></thead>
                <tbody>
                  {Object.entries(ts.buses).map(([id, r]) => (
                    <tr key={id} {...pick(id)}><td>{name(id)}</td><td className="num">{r.vn_kv}</td><td className="num">{fmt(r.vm_min, 4)}</td>
                      <td className="num">{fmt(r.vm_max, 4)}</td><td className="num">{fmt(r.vm_mean, 4)}</td>
                      <td className={`num ${r.hours_low ? 'bad' : ''}`}>{fmt(r.hours_low)}</td><td className={`num ${r.hours_high ? 'bad' : ''}`}>{fmt(r.hours_high)}</td></tr>
                  ))}
                </tbody>
              </table>
              <table>
                <thead><tr><th>支路</th><th>最大负载率 %</th><th>平均负载率 %</th><th>过载 h</th><th>损耗电量 MWh</th><th>档位范围</th><th>调档次数</th></tr></thead>
                <tbody>
                  {Object.entries(ts.branches).map(([id, r]) => (
                    <tr key={id} {...pick(id)}><td>{name(id)}</td><td className="num">{fmt(r.loading_max, 1)}</td><td className="num">{fmt(r.loading_mean, 1)}</td>
                      <td className={`num ${r.hours_over ? 'bad' : ''}`}>{fmt(r.hours_over)}</td><td className="num">{fmt(r.e_loss_mwh, 3)}</td>
                      <td className="num">{r.tap_operations === null ? '' : `${r.tap_min} ~ ${r.tap_max}`}</td><td className="num">{r.tap_operations ?? ''}</td></tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="note">
              {ts.control === 'closed'
                ? '闭环：每个时步内无功-电压下垂、有载调压、过电压限发依次迭代到稳定，得到的是准稳态平衡点，不含调压延时和控制动态。网络限发的电量并网时由下网补足，储能计划不重算。'
                : '开环回放：各元件功率取自上面的铜板平衡结果，分接头固定在当前档位，网络约束不反馈给调度。'}
            </p>
          </>
        )}
        {issues.length > 0 && (
          <table className="issues">
            <tbody>{issues.map((i, n) => (
              <tr key={n}><td className={`sev ${i.severity}`}>{{ error: '错误', warning: '警告', info: '提示' }[i.severity]}</td><td>{i.message}</td></tr>
            ))}</tbody>
          </table>
        )}
      </section>
    </div>
  )
}
