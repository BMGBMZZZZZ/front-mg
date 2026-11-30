import { useEffect, useState } from 'react'
import { api } from './api'
import { Palette } from './panels/Palette'
import { Properties } from './panels/Properties'
import { Results } from './panels/Results'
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
      </header>
      <main>
        <Palette />
        <div className="center">
          <div className="canvas"><Canvas /></div>
          <Results />
        </div>
        <Properties />
      </main>
      <footer>
        <span>{s.status}</span>
        <span className="spacer" />
        {s.engines.filter((e) => !e.available).map((e) => <span key={e.name} className="muted">{e.label}：{e.reason}</span>)}
      </footer>
    </div>
  )
}
