import { fmt } from '../schema'
import { useStore } from '../store'

const SEV = { error: '错误', warning: '警告', info: '提示' } as const
const MODE = { grid: '并网', island: '孤岛', dead: '失电' } as const
const KIND = { comp: '无功补偿', grounding: '接地装置', ext_grid: '外部电网', load: '负荷', sgen: '跟网型电源', storage: '储能', syncgen: '同步机', line: '线路', trafo: '变压器' } as Record<string, string>

export function Results() {
  const tab = useStore((s) => s.tab)
  const setTab = useStore((s) => s.setTab)
  const sc = useStore((s) => s.sc)
  const zones = useStore((s) => s.zones)
  const n1 = useStore((s) => s.n1)
  const batch = useStore((s) => s.batch)
  const typical = useStore((s) => s.typical)
  const deleteScenario = useStore((s) => s.deleteScenario)
  const validation = useStore((s) => s.validation)
  const result = useStore((s) => s.result)
  const stale = useStore((s) => s.stale)
  const index = useStore((s) => s.index)
  const select = useStore((s) => s.select)
  const selectedId = useStore((s) => s.selectedId)
  const name = (id: string) => index[id]?.el.name || id
  const issues = [...validation, ...(result?.issues ?? []), ...(sc?.issues ?? [])]
  const order = { error: 0, warning: 1, info: 2 }
  issues.sort((a, b) => order[a.severity] - order[b.severity])
  const rowProps = (id: string | null) => ({
    className: id && id === selectedId ? 'sel' : '',
    onClick: () => id && index[id] && select(id),
  })
  const tabs: [string, string][] = [
    ['msg', `提示信息（${issues.length}）`], ['bus', '母线'], ['branch', '支路'], ['inj', '电源与负荷'], ['island', '电气岛'],
    ['sc', '短路'], ['zone', '接地区'], ['n1', 'N-1'], ['batch', '批量与包络'], ['typical', '整定典型值'],
  ]
  const lfTab = ['bus', 'branch', 'inj', 'island'].includes(tab)
  const scv = (id: string, fault: string, c: string, key: 'ikss_ka' | 'ip_ka' | 'ith_ka' = 'ikss_ka') =>
    fmt(sc?.buses[id]?.values[fault]?.[c]?.[key])
  const N1SEV = ['正常', '越限', '失负荷或失接地', '不收敛']
  const NEU: Record<string, string> = { solid: '直接接地', isolated: '不接地', resistance: '电阻接地', resonant: '消弧线圈接地' }

  return (
    <section className="results">
      <nav>
        {tabs.map(([k, label]) => (
          <button key={k} className={tab === k ? 'on' : ''} onClick={() => setTab(k)}>{label}</button>
        ))}
        {stale && <span className="stale-flag">模型已修改，结果已过期，请重新计算</span>}
      </nav>
      <div className={`table-wrap ${stale && tab !== 'msg' && tab !== 'typical' ? 'stale' : ''}`}>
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
        {lfTab && !result && <p className="empty">尚无潮流结果。</p>}
        {tab === 'sc' && (!sc ? <p className="empty">尚无短路结果。点击"短路"。</p> : (
          <>
            <table>
              <thead>
                <tr>
                  <th rowSpan={2}>母线</th><th rowSpan={2}>Un kV</th><th rowSpan={2}>方法</th>
                  <th colSpan={3}>三相 Ik″ / ip / Ith（最大）kA</th><th>三相最小</th>
                  <th colSpan={2}>两相 Ik″ kA</th><th colSpan={2}>单相接地 Ik″ kA</th><th colSpan={2}>非有效接地系统接地电流 A</th>
                </tr>
                <tr><th>Ik″</th><th>ip</th><th>Ith</th><th>Ik″</th><th>最大</th><th>最小</th><th>最大</th><th>最小</th><th>电容电流</th><th>电阻分量</th></tr>
              </thead>
              <tbody>
                {Object.entries(sc.buses).map(([id, r]) => (
                  <tr key={id} {...rowProps(id)}>
                    <td>{name(id)}</td><td className="num">{r.vn_kv}</td>
                    <td><span className={`tag ${r.method === 'estimate' ? 'est' : ''}`}>{r.method === 'estimate' ? '估算' : r.method === 'iec60909' ? 'IEC 60909' : '–'}</span></td>
                    <td className="num">{scv(id, '3ph', 'max')}</td><td className="num">{scv(id, '3ph', 'max', 'ip_ka')}</td><td className="num">{scv(id, '3ph', 'max', 'ith_ka')}</td>
                    <td className="num">{scv(id, '3ph', 'min')}</td>
                    <td className="num">{scv(id, '2ph', 'max')}</td><td className="num">{scv(id, '2ph', 'min')}</td>
                    <td className="num">{scv(id, '1ph', 'max')}</td><td className="num">{scv(id, '1ph', 'min')}</td>
                    <td className="num">{fmt(r.earth_ic_a, 1)}</td><td className="num">{fmt(r.earth_ir_a, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="note">
              最大值用电压系数 cmax 并计入逆变型电源（按厂家故障电流倍数的电流源）；最小值用 cmin、系统最小方式，不计逆变型电源。
              "估算"为纯逆变器孤岛的上下界，不是 IEC 60909 结果。空白表示该量未计算，原因见"提示信息"。
            </p>
          </>
        ))}
        {tab === 'zone' && (zones.length === 0 ? <p className="empty">运行"短路"后显示各接地区的接地状况。</p> : (
          <>
            <table>
              <thead><tr><th>电压 kV</th><th>母线</th><th>设计接地方式</th><th>当前接地点</th><th>状态</th><th>零序电容 µF</th><th>电容电流 A</th><th>电阻分量 A</th></tr></thead>
              <tbody>
                {zones.map((z) => (
                  <tr key={z.index} {...rowProps(z.buses[0])}>
                    <td className="num">{z.vn_kv}</td><td>{z.buses.map(name).join('、')}</td><td>{NEU[z.design]}</td>
                    <td>{z.points.length ? z.points.map((p) => `${name(p.element)}（${NEU[p.mode]}）`).join('、') : '无'}</td>
                    <td className={z.ok ? '' : 'bad'}>{z.ok ? '符合' : '不符合'}</td>
                    <td className="num">{fmt(z.c0_total_uf, 3)}{z.c0_assumed ? ' *' : ''}</td>
                    <td className="num">{fmt(z.ic_a, 1)}</td><td className="num">{fmt(z.ir_a, 0)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="note">接地区：同一电气岛内不经变压器相连的母线。电容电流 Ic = √3·ω·C0·Un。带 * 表示有线路缺零序电容，以正序电容代替。是否需装消弧线圈或改电阻接地的电流限值须按 GB/T 50064 现行版核对，本程序不做判定。</p>
          </>
        ))}
        {tab === 'n1' && (!n1 ? <p className="empty">尚无 N-1 结果。点击"N-1"。</p> : (
          <>
            <table>
              <thead><tr><th>退出元件</th><th>类型</th><th>结论</th><th>转孤岛</th><th>Δf Hz</th><th>失负荷 MW</th><th>最低电压 pu</th><th>所在母线</th><th>最大负载率 %</th><th>所在支路</th><th>越限数</th></tr></thead>
              <tbody>
                {n1.map((r) => (
                  <tr key={r.element} {...rowProps(r.element)}>
                    <td>{r.name}</td><td>{KIND[r.kind]}</td><td className={`sev-${r.severity}`}>{N1SEV[r.severity]}</td>
                    <td>{r.islanded ? '是' : ''}</td><td className="num">{fmt(r.delta_f_hz, 3)}</td>
                    <td className="num">{fmt(r.lost_load_mw, 2)}</td><td className="num">{fmt(r.min_vm_pu, 4)}</td><td>{r.min_vm_bus ? name(r.min_vm_bus) : ''}</td>
                    <td className="num">{fmt(r.max_loading_percent, 1)}</td><td>{r.max_loading_element ? name(r.max_loading_element) : ''}</td>
                    <td className="num">{r.violations}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="note">基于当前运行状态，逐一退出线路、变压器和电源后重算潮流并检查接地。未含母线故障和备自投等自动装置动作。</p>
          </>
        ))}
        {tab === 'batch' && (!batch ? <p className="empty">尚无批量结果。先用"存为运行方式"建立若干方式，再点击"批量"。</p> : (
          <>
            <table>
              <thead><tr><th>运行方式</th><th>状态</th><th>方式</th><th>Δf Hz</th><th>下网 MW</th><th>网损 MW</th><th>电压范围 pu</th><th>最大负载率 %</th><th>错误</th><th>警告</th><th /></tr></thead>
              <tbody>
                {batch.scenarios.map((x) => (
                  <tr key={x.id}>
                    <td>{x.name}</td><td className={x.ran && x.converged ? '' : 'bad'}>{!x.ran ? '未计算' : x.converged ? '收敛' : '不收敛'}</td>
                    <td>{x.modes.filter((m) => m !== 'dead').map((m) => MODE[m as keyof typeof MODE]).join(' + ')}</td>
                    <td className="num">{fmt(x.delta_f_hz, 3)}</td><td className="num">{fmt(x.p_grid_mw)}</td><td className="num">{fmt(x.losses_mw, 3)}</td>
                    <td className="num">{fmt(x.min_vm_pu, 3)} ~ {fmt(x.max_vm_pu, 3)}</td><td className="num">{fmt(x.max_loading_percent, 1)}</td>
                    <td className={`num ${x.errors ? 'bad' : ''}`}>{x.errors}</td><td className="num">{x.warnings}</td>
                    <td>{x.id !== 'current' && <button onClick={() => deleteScenario(x.id)}>删除方式</button>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <table>
              <thead><tr><th>母线</th><th>Un kV</th><th>Ik″ 最大 kA</th><th>ip 最大 kA</th><th>出现于</th><th>Ik″ 最小 kA</th><th>出现于</th><th>最大/最小</th></tr></thead>
              <tbody>
                {batch.envelope.map((e) => (
                  <tr key={e.bus} {...rowProps(e.bus)}>
                    <td>{name(e.bus)}</td><td className="num">{e.vn_kv}</td>
                    <td className="num">{fmt(e.ik_max_ka)}</td><td className="num">{fmt(e.ip_max_ka)}</td><td>{e.ik_max_case}</td>
                    <td className="num">{fmt(e.ik_min_ka)}</td><td>{e.ik_min_case}</td>
                    <td className={`num ${(e.ratio ?? 0) > 5 ? 'bad' : ''}`}>{fmt(e.ratio, 1)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <p className="note">最大值包络用于设备开断、关合与动热稳定校核；最小值包络用于保护灵敏度校验。两者之比大于 5 的母线标红：单套过流定值难以兼顾，需考虑多定值区或改用其他保护原理。</p>
          </>
        ))}
        {tab === 'typical' && (
          <>
            <p className="note bad">草稿，全部条目未对照标准原文核对。"假设"类为电网侧边界的占位值，没有依据，只用作区间扫描的起点。</p>
            <table>
              <thead><tr><th>分组</th><th>名称</th><th>取值</th><th>范围</th><th>单位</th><th>适用</th><th>性质</th><th>出处（未核对）</th><th>说明</th></tr></thead>
              <tbody>
                {typical.map((t) => (
                  <tr key={t.key}>
                    <td>{t.group}</td><td>{t.name}</td><td className="num">{t.value ?? '–'}</td>
                    <td className="num">{t.min ?? ''}{t.min !== null || t.max !== null ? ' ~ ' : ''}{t.max ?? ''}</td><td>{t.unit}</td><td>{t.applies}</td>
                    <td><span className={`tag ${t.grade}`}>{t.grade}</span></td><td>{t.basis}</td><td className="wrap">{t.note}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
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
