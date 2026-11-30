# front-mg

微电网电气仿真前端：参数化建模、工况编排、结果后处理与整定规则引擎的前后处理平台。
计算引擎以 DIgSILENT PowerFactory 2024 为主，兼容 pandapower。设计方案见 [docs/design.md](docs/design.md)。

## 当前进度（P0）

| 内容 | 状态 |
|---|---|
| 规范数据模型（`backend/mgsim/model.py`） | 已完成，P0 为"母线 + 母联开关"简化模型 |
| 引擎适配层接口与能力声明（`backend/mgsim/engines/base.py`） | 已完成 |
| pandapower 对称潮流，含构网源下垂孤岛潮流 | 已完成，有测试 |
| 拓扑校验（接线、电压等级、电气岛、失电岛） | 基础规则已完成；接地检查、N-1 未做 |
| 单线图编辑器（React Flow） | 技术验证通过 |
| PowerFactory 适配器 | 未实现，仅可用性探测（P1） |
| 短路、时序潮流、电力电量平衡、整定 | 未开始（P1–P3） |

## 运行

需要 Python 3.10 及以上、Node.js 18 及以上。

```bash
cd backend
python -m venv ../.venv && . ../.venv/bin/activate
pip install -r requirements.txt
```

```bash
cd frontend
npm install
npm run build
```

```bash
cd backend
uvicorn mgsim.api:app --port 8000
```

浏览器打开 <http://localhost:8000>。工程保存在仓库根目录的 `projects/<工程名>/model.json`，
可用环境变量 `MGSIM_PROJECTS` 改到别处。

前端开发时另开一个终端运行 `npm run dev`（`/api` 自动代理到 8000 端口）。

## 测试

```bash
cd backend
python -m pytest
```

测试内容：与原生 pandapower 同网络逐位比对；两节点线路手算电压方程校核；
设计方案 §4.4 的下垂分担验算案例（解析解）；经网络的下垂分担比例；拓扑校验与接口。

## 建模约定与局限

- 功率符号：电源与储能以注入电网为正（储能放电为正），负荷以吸收为正，外部电网以下网为正。
- 并网时构网型储能与同步机按 PV 节点处理，无功受额定容量限制。
- 孤岛时构网型储能与同步机按有功-频率下垂分担不平衡功率，频率偏差为
  Δf = −Σ(Pᵢ − P_set,ᵢ) / ΣKᵢ，Kᵢ = Sn,ᵢ / (下垂 × fn)。只反映稳态一次调频，
  不含无功-电压下垂、二次调节和切换暂态。
- 电压偏差限值中，35 kV 及以上的 ±5 % 是默认假设，须按项目在"项目定义"中修改。
- 单线图压力测试（无头浏览器）：约 900 个元件打开 0.75 s、拖动约 59 帧/秒；
  约 3000 个元件打开约 2 s，拖动帧率未测。
