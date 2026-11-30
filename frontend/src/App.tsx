import { useEffect, useState } from 'react'
import { api } from './api'
import { Palette } from './panels/Palette'
import { Properties } from './panels/Properties'
import { Results } from './panels/Results'
import { TimeView } from './panels/TimeView'
import { Canvas } from './sld/Canvas'
import { emptyModel, useStore } from './store'

function OpenMenu() {
  const [names, setNames] = useState<string[] | null>(null)
  const open = useStore((s) => s.open)
  return (
    <span className="menu">
      <button onClick={async () => setNames(names ? null : await api.projects().catch(() => []))}>打开</button>
      {names && (
        <ul>
          {names.length === 0 && <li className="none">没有已保存的工程</li>}
          {names.map((nm) => (
            <li key={nm} onClick={() => { setNames(null); void open(nm) }}>{nm}</li>
          ))}
        </ul>
      )}
    </span>
  )
}

export default function App() {
  const s = useStore()
  useEffect(() => { void s.init() }, []) // eslint-disable-line react-hooks/exhaustive-deps
  const current = s.engines.find((e) => e.name === s.engine)

  return (
    <div className="app">
      <header>
        <strong className="brand">front-mg</strong>
        <span className="project">{s.model.meta.name}</span>
        <button onClick={() => s.setModel(emptyModel(), '已新建空白工程')}>新建</button>
        <OpenMenu />
        <button onClick={() => void s.save()} disabled={s.busy}>保存</button>
        <button onClick={() => void s.loadExample()} disabled={s.busy}>示例</button>
        <span className="sep" />
        <span className="seg">
          <button className={s.view === 'grid' ? 'on' : ''} onClick={() => s.setView('grid')}>网架与计算</button>
          <button className={s.view === 'time' ? 'on' : ''} onClick={() => s.setView('time')}>平衡与时序</button>
        </span>
        <span className="sep" />
        <label className="engine">
          运行方式
          <select value="" onChange={(e) => e.target.value && s.applyScenario(e.target.value)}>
            <option value="">套用…（共 {s.model.scenarios.length} 个）</option>
            {s.model.scenarios.map((sc) => <option key={sc.id} value={sc.id}>{sc.name}</option>)}
          </select>
        </label>
        <button
          title="把当前开关状态、出力、负荷、分接头、中性点接地方式存为一个运行方式；同名则更新"
          onClick={() => {
            const name = window.prompt('运行方式名称（同名则更新）')
            if (name?.trim()) s.saveScenario(name.trim())
          }}
        >存为运行方式</button>
        <span className="spacer" />
        <label className="engine">
          引擎
          <select value={s.engine} onChange={(e) => s.setEngine(e.target.value)}>
            {s.engines.map((e) => (
              <option key={e.name} value={e.name} disabled={!e.available}>
                {e.label}{e.version ? ` ${e.version}` : ''}{e.available ? '' : '（不可用）'}
              </option>
            ))}
          </select>
        </label>
        <button onClick={() => void s.runValidate()} disabled={s.busy}>校验</button>
        <button className="primary" onClick={() => void s.runLoadflow()} disabled={s.busy || !current?.available}>运行潮流</button>
        <button className="primary" onClick={() => void s.runShortCircuit()} disabled={s.busy || !current?.available}>短路</button>
        <button onClick={() => void s.runN1()} disabled={s.busy || !current?.available}>N-1</button>
        <button onClick={() => void s.runBatch()} disabled={s.busy || !current?.available} title="对全部运行方式计算潮流和短路，并给出短路电流包络">批量</button>
      </header>
      {s.view === 'time' ? <main><TimeView /></main> : (
        <main>
          <Palette />
          <div className="center">
            <div className="canvas"><Canvas /></div>
            <Results />
          </div>
          <Properties />
        </main>
      )}
      <footer>
        <span>{s.status}</span>
        <span className="spacer" />
        {s.engines.filter((e) => !e.available).map((e) => <span key={e.name} className="muted">{e.label}：{e.reason}</span>)}
      </footer>
    </div>
  )
}
