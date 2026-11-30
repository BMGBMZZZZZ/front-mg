import { useState } from 'react'
import { fmt } from '../schema'
import { useStore } from '../store'

const SEV = { error: '错误', warning: '警告', info: '提示' } as const
const MODE = { grid: '并网', island: '孤岛', dead: '失电' } as const
const KIND = { ext_grid: '外部电网', load: '负荷', sgen: '跟网型电源', storage: '储能', syncgen: '同步机', line: '线路', trafo: '变压器' } as Record<string, string>

export function Results() {
  const [tab, setTab] = useState<'msg' | 'bus' | 'branch' | 'inj' | 'island'>('msg')
  const validation = useStore((s) => s.validation)
  const result = useStore((s) => s.result)
  const stale = useStore((s) => s.stale)
  const index = useStore((s) => s.index)
  const select = useStore((s) => s.select)
  const selectedId = useStore((s) => s.selectedId)
  const name = (id: string) => index[id]?.el.name || id
  const issues = [...validation, ...(result?.issues ?? [])]
  const order = { error: 0, warning: 1, info: 2 }
  issues.sort((a, b) => order[a.severity] - order[b.severity])
  const rowProps = (id: string | null) => ({
    className: id && id === selectedId ? 'sel' : '',
    onClick: () => id && index[id] && select(id),
  })
  const tabs: [typeof tab, string][] = [
    ['msg', `提示信息（${issues.length}）`], ['bus', '母线'], ['branch', '支路'], ['inj', '电源与负荷'], ['island', '电气岛'],
  ]

  return (
    <section className="results">
      <nav>
        {tabs.map(([k, label]) => (
          <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{label}</button>
        ))}
        {stale && <span className="stale-flag">模型已修改，结果已过期，请重新计算</span>}
      </nav>
      <div className={`table-wrap ${stale && tab !== 'msg' ? 'stale' : ''}`}>
        {tab === 'msg' && (
          issues.length === 0 ? <p className="empty">暂无信息。点击"校验"或"运行潮流"。</p> : (
            <table>
              <tbody>
                {issues.map((i, k) => (
                  <tr key={k} {...rowProps(i.element)}>
                    <td className={`sev ${i.severity}`}>{SEV[i.severity]}</td>
                    <td>{i.message}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          )
        )}
        {tab !== 'msg' && !result && <p className="empty">尚无潮流结果。</p>}
        {tab === 'bus' && result && (
          <table>
            <thead><tr><th>母线</th><th>Un kV</th><th>U pu</th><th>U kV</th><th>偏差 %</th><th>相角 °</th></tr></thead>
            <tbody>
              {Object.entries(result.buses).map(([id, r]) => (
                <tr key={id} {...rowProps(id)}>
                  <td>{name(id)}</td><td className="num">{index[id]?.el.vn_kv as number}</td>
                  {r.energized ? (
                    <>
                      <td className="num">{fmt(r.vm_pu, 4)}</td><td className="num">{fmt(r.v_kv, 3)}</td>
                      <td className={`num ${r.violation ? 'bad' : ''}`}>{fmt(r.deviation_pct)}</td><td className="num">{fmt(r.va_deg)}</td>
                    </>
                  ) : <td colSpan={4} className="bad">失电</td>}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {tab === 'branch' && result && (
          <table>
            <thead><tr><th>支路</th><th>类型</th><th>负载率 %</th><th>I kA</th><th>首端 P MW</th><th>首端 Q Mvar</th><th>末端 P MW</th><th>末端 Q Mvar</th><th>损耗 MW</th></tr></thead>
            <tbody>
              {Object.entries(result.branches).map(([id, r]) => (
                <tr key={id} {...rowProps(id)}>
                  <td>{name(id)}</td><td>{KIND[r.kind]}</td>
                  {r.energized ? (
                    <>
                      <td className={`num ${r.violation ? 'bad' : ''}`}>{fmt(r.loading_percent, 1)}</td><td className="num">{fmt(r.i_ka, 4)}</td>
                      <td className="num">{fmt(r.p_from_mw, 3)}</td><td className="num">{fmt(r.q_from_mvar, 3)}</td>
                      <td className="num">{fmt(r.p_to_mw, 3)}</td><td className="num">{fmt(r.q_to_mvar, 3)}</td><td className="num">{fmt(r.pl_mw, 4)}</td>
                    </>
                  ) : <td colSpan={7} className="bad">未带电</td>}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {tab === 'inj' && result && (
          <>
            <table>
              <thead><tr><th>元件</th><th>类型</th><th>P MW</th><th>Q Mvar</th><th>容量占用 %</th></tr></thead>
              <tbody>
                {Object.entries(result.injections).map(([id, r]) => (
                  <tr key={id} {...rowProps(id)}>
                    <td>{name(id)}</td><td>{KIND[r.kind]}</td>
                    {r.energized ? (
                      <>
                        <td className="num">{fmt(r.p_mw, 3)}</td><td className="num">{fmt(r.q_mvar, 3)}</td>
                        <td className={`num ${(r.s_loading_percent ?? 0) > 100 ? 'bad' : ''}`}>{fmt(r.s_loading_percent, 1)}</td>
                      </>
                    ) : <td colSpan={3} className="bad">未带电</td>}
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="note">符号约定：电源与储能以注入电网为正（储能放电为正）；负荷以吸收为正；外部电网以下网（流入本站）为正。</p>
          </>
        )}
        {tab === 'island' && result && (
          <>
            <table>
              <thead><tr><th>电气岛</th><th>方式</th><th>母线数</th><th>收敛</th><th>频率 Hz</th><th>Δf Hz</th><th>负荷 MW</th><th>站内电源 MW</th><th>下网 MW</th><th>网损 MW</th><th>构网源</th></tr></thead>
              <tbody>
                {result.islands.map((i) => (
                  <tr key={i.index} {...rowProps(i.buses[0])}>
                    <td>{i.index + 1}</td><td className={i.mode === 'dead' ? 'bad' : ''}>{MODE[i.mode]}</td><td className="num">{i.buses.length}</td>
                    <td className={i.converged ? '' : 'bad'}>{i.converged ? '是' : '否'}</td>
                    <td className="num">{fmt(i.f_hz, 3)}</td><td className="num">{fmt(i.delta_f_hz, 3)}</td>
                    <td className="num">{fmt(i.p_load_mw, 3)}</td><td className="num">{fmt(i.p_gen_mw, 3)}</td>
                    <td className="num">{fmt(i.p_grid_mw, 3)}</td><td className="num">{fmt(i.losses_mw, 4)}</td>
                    <td>{i.forming.map(name).join('、')}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="note">孤岛频率仅为有功-频率下垂的稳态值，不含二次调频与暂态过程；能否成功切换须另做暂态验证。</p>
          </>
        )}
      </div>
    </section>
  )
}
