"""时序潮流（M5）：开环回放。各元件功率取自电力电量平衡（M2）的调度结果，逐步求解潮流。

局限
----
- 开环：网络约束不反馈给调度；分接头固定在当前档位，无功设定不随时间变化。
- 并网时构网储能有功按调度值；孤岛时构网源按下垂承担不平衡（即网损），因此其实际电量
  与铜板平衡结果有偏差，偏差量在结果中给出。
- 逐母线、逐支路只保留统计量，不保留全时段序列。
"""
from __future__ import annotations

import math
from typing import Callable, Optional

import numpy as np
import pandapower as pp
from pydantic import BaseModel, Field

from .balance import BalanceResult, Dispatch, run_balance
from .engines.pandapower_adapter import PandapowerAdapter
from .model import NetworkModel
from .topology import find_islands
from .validate import Issue


class BusStat(BaseModel):
    vn_kv: float
    vm_min: Optional[float] = None
    vm_max: Optional[float] = None
    vm_mean: Optional[float] = None
    hours_low: float = 0.0
    hours_high: float = 0.0


class BranchStat(BaseModel):
    kind: str
    loading_max: Optional[float] = None
    loading_mean: Optional[float] = None
    hours_over: float = 0.0
    e_loss_mwh: float = 0.0


class TimeseriesResult(BaseModel):
    engine: str
    step_min: int
    n_steps: int
    series: dict[str, list[Optional[float]]] = Field(default_factory=dict)
    buses: dict[str, BusStat] = Field(default_factory=dict)
    branches: dict[str, BranchStat] = Field(default_factory=dict)
    kpis: dict[str, Optional[float]] = Field(default_factory=dict)
    balance: BalanceResult
    issues: list[Issue] = Field(default_factory=list)


def run_timeseries(model: NetworkModel, progress: Callable[[float], None] = lambda f: None) -> TimeseriesResult:
    adapter = PandapowerAdapter()
    meta = model.meta
    disp: Dispatch = run_balance(model)
    n, dt = disp.n, meta.ts_step_min / 60.0
    res = TimeseriesResult(engine=f"pandapower {pp.__version__}", step_min=meta.ts_step_min, n_steps=n,
                           balance=disp.result)
    vn = {b.id: b.vn_kv for b in model.buses}
    lim = {}
    for b in model.buses:
        lo, hi = -100.0, 100.0
        for r in meta.voltage_limits:
            if r.vn_min_kv < b.vn_kv <= r.vn_max_kv:
                lo, hi = r.lower_pct, r.upper_pct
                break
        lim[b.id] = (1 + lo / 100, 1 + hi / 100)
    loads = {e.id: e for e in model.loads}
    stores = {e.id: e for e in model.storages}

    nan = np.full(n, np.nan)
    vm_min, vm_max, load_max = nan.copy(), nan.copy(), nan.copy()
    losses, grid_p, grid_q, dfreq = np.zeros(n), np.zeros(n), np.zeros(n), nan.copy()
    failed = np.zeros(n, dtype=bool)
    v_viol, overload = np.zeros(n, dtype=bool), np.zeros(n, dtype=bool)
    e_form_actual = 0.0

    islands = [i for i in find_islands(model) if i.mode != "dead"]
    for k, isl in enumerate(islands):
        net, idx = adapter.build_island_net(model, isl)
        by = lambda table: [(eid, i) for eid, (t, i) in idx.items() if t == table]  # noqa: E731
        bus_rows, line_rows, trafo_rows = by("bus"), by("line"), by("trafo")
        b_ids = [e for e, _ in bus_rows]
        b_pos = [i for _, i in bus_rows]
        lo = np.array([lim[e][0] for e in b_ids])
        hi = np.array([lim[e][1] for e in b_ids])
        # 各表逐步赋值所需的矩阵，行顺序与 pandapower 表一致
        ld = by("load")
        ld_p = np.array([loads[e].p_mw * disp.load_factor[e] for e, _ in ld]).reshape(len(ld), n)
        ld_q = np.array([loads[e].q_mvar * disp.load_factor[e] for e, _ in ld]).reshape(len(ld), n)
        sg = by("sgen")
        sg_p = np.array([disp.sgen_p[e] for e, _ in sg]).reshape(len(sg), n)
        st = by("storage")
        st_p = np.array([-disp.storage_p[e] for e, _ in st]).reshape(len(st), n)  # 负荷惯例
        gn = by("gen")
        gn_p = np.array([disp.storage_p[e] if e in stores else np.full(n, net.gen.p_mw[i]) for e, i in gn]
                        ).reshape(len(gn), n)
        gn_sn = np.array([net.gen.sn_mva[i] for _, i in gn])
        k_sum = float(net.gen.slack_weight.sum()) if isl.mode == "island" else 0.0
        single = isl.mode == "island" and len(net.line) == 0 and len(net.trafo) == 0

        nb, nl, nt = len(b_ids), len(line_rows), len(trafo_rows)
        s_min, s_max, s_sum = np.full(nb, np.inf), np.full(nb, -np.inf), np.zeros(nb)
        c_lo, c_hi, c_ok = np.zeros(nb), np.zeros(nb), 0
        br_max, br_sum = np.zeros(nl + nt), np.zeros(nl + nt)
        br_over, br_loss = np.zeros(nl + nt), np.zeros(nl + nt)
        first = True
        for t in range(n):
            if len(ld):
                net.load.loc[[i for _, i in ld], "p_mw"] = ld_p[:, t]
                net.load.loc[[i for _, i in ld], "q_mvar"] = ld_q[:, t]
            if len(sg):
                net.sgen.loc[[i for _, i in sg], "p_mw"] = sg_p[:, t]
            if len(st):
                net.storage.loc[[i for _, i in st], "p_mw"] = st_p[:, t]
            if len(gn):
                rows = [i for _, i in gn]
                net.gen.loc[rows, "p_mw"] = gn_p[:, t]
                q = np.sqrt(np.clip(gn_sn ** 2 - gn_p[:, t] ** 2, 0, None))
                net.gen.loc[rows, "max_q_mvar"] = q
                net.gen.loc[rows, "min_q_mvar"] = -q
            try:
                if single:
                    adapter._solve_single_node_island(net)
                elif isl.mode == "island":
                    pp.runpp(net, distributed_slack=True, calculate_voltage_angles=False,
                             init="flat" if first else "results")
                else:
                    pp.runpp(net, enforce_q_lims=len(net.gen) > 0, calculate_voltage_angles=False,
                             init="auto" if first else "results")
                first = False
            except Exception:
                failed[t] = True
                first = True
                continue
            vm = net.res_bus.vm_pu.values[b_pos]
            s_min, s_max, s_sum = np.minimum(s_min, vm), np.maximum(s_max, vm), s_sum + vm
            c_lo += vm < lo - 1e-9
            c_hi += vm > hi + 1e-9
            c_ok += 1
            vm_min[t] = np.nanmin([vm_min[t], vm.min()])
            vm_max[t] = np.nanmax([vm_max[t], vm.max()])
            v_viol[t] |= bool(((vm < lo - 1e-9) | (vm > hi + 1e-9)).any())
            if nl + nt:
                ldg = np.concatenate([net.res_line.loading_percent.values[[i for _, i in line_rows]] if nl else [],
                                      net.res_trafo.loading_percent.values[[i for _, i in trafo_rows]] if nt else []])
                pl = np.concatenate([net.res_line.pl_mw.values[[i for _, i in line_rows]] if nl else [],
                                     net.res_trafo.pl_mw.values[[i for _, i in trafo_rows]] if nt else []])
                br_max, br_sum = np.maximum(br_max, ldg), br_sum + ldg
                br_over += ldg > meta.max_loading_percent + 1e-9
                br_loss += pl * dt
                load_max[t] = np.nanmax([load_max[t], ldg.max()])
                overload[t] |= bool((ldg > meta.max_loading_percent + 1e-9).any())
                losses[t] += pl.sum()
            if len(net.ext_grid):
                grid_p[t] += net.res_ext_grid.p_mw.sum()
                grid_q[t] += net.res_ext_grid.q_mvar.sum()
            if isl.mode == "island":
                dp = float(net.res_gen.p_mw.sum() - gn_p[:, t].sum())
                dfreq[t] = -dp / k_sum if k_sum else np.nan
                e_form_actual += dp * dt
            if t % 20 == 0:
                progress((k + t / n) / len(islands))

        for j, e in enumerate(b_ids):
            res.buses[e] = BusStat(vn_kv=vn[e], vm_min=float(s_min[j]) if c_ok else None,
                                   vm_max=float(s_max[j]) if c_ok else None,
                                   vm_mean=float(s_sum[j] / c_ok) if c_ok else None,
                                   hours_low=float(c_lo[j] * dt), hours_high=float(c_hi[j] * dt))
        for j, (e, _) in enumerate(line_rows + trafo_rows):
            res.branches[e] = BranchStat(kind="line" if j < nl else "trafo", loading_max=float(br_max[j]),
                                         loading_mean=float(br_sum[j] / c_ok) if c_ok else None,
                                         hours_over=float(br_over[j] * dt), e_loss_mwh=float(br_loss[j]))

    def clean(a):
        return [None if (isinstance(x, float) and math.isnan(x)) else float(x) for x in a.tolist()]

    res.series = {"vm_min": clean(vm_min), "vm_max": clean(vm_max), "loading_max": clean(load_max),
                  "losses": clean(losses), "grid_p": clean(grid_p), "grid_q": clean(grid_q),
                  "delta_f": clean(dfreq)}
    bal = disp.result.kpis
    e_imp = float(np.clip(grid_p, 0, None).sum() * dt)
    e_exp = float(np.clip(-grid_p, 0, None).sum() * dt)
    e_loss = float(losses.sum() * dt)
    res.kpis = {
        "failed_steps": float(failed.sum()),
        "hours_v_violation": float(v_viol.sum() * dt), "hours_overload": float(overload.sum() * dt),
        "vm_min": None if np.all(np.isnan(vm_min)) else float(np.nanmin(vm_min)),
        "vm_max": None if np.all(np.isnan(vm_max)) else float(np.nanmax(vm_max)),
        "loading_max": None if np.all(np.isnan(load_max)) else float(np.nanmax(load_max)),
        "e_loss_mwh": e_loss,
        "loss_pct_of_load": e_loss / bal["e_load_mwh"] * 100 if bal["e_load_mwh"] else None,
        "e_import_mwh": e_imp, "e_export_mwh": e_exp,
        "e_import_dev_mwh": e_imp - bal["e_import_mwh"], "e_export_dev_mwh": e_exp - bal["e_export_mwh"],
        "e_forming_dev_mwh": e_form_actual,
        "delta_f_min": None if np.all(np.isnan(dfreq)) else float(np.nanmin(dfreq)),
        "delta_f_max": None if np.all(np.isnan(dfreq)) else float(np.nanmax(dfreq)),
    }
    if bal["e_unmet_mwh"] > 1e-9:
        res.issues.append(Issue(
            severity="error", code="TS_UNMET", element=None,
            message=f"铜板平衡存在缺电 {bal['e_unmet_mwh']:.2f} MWh。时序潮流中这部分由平衡节点或构网源超额承担"
                    "（不受容量和 SOC 限制），相应时段的结果不代表可运行状态，须先调整电源、储能或负荷"))
    if failed.any():
        res.issues.append(Issue(severity="error", code="TS_FAILED", element=None,
                                message=f"{int(failed.sum())} 个时步潮流不收敛（首个为第 {int(np.argmax(failed)) + 1} 步）"))
    for e, s in res.buses.items():
        if s.hours_low or s.hours_high:
            res.issues.append(Issue(severity="warning", code="TS_V", element=e,
                                    message=f"母线 {next(b.name or b.id for b in model.buses if b.id == e)} 电压越限："
                                            f"偏低 {s.hours_low:g} h，偏高 {s.hours_high:g} h"
                                            f"（范围 {s.vm_min:.4f} ~ {s.vm_max:.4f} pu）"))
    for e, s in res.branches.items():
        if s.hours_over:
            nm = next(x.name or x.id for x in model.lines + model.trafos if x.id == e)
            res.issues.append(Issue(severity="warning", code="TS_LOAD", element=e,
                                    message=f"{nm} 过载 {s.hours_over:g} h，最大负载率 {s.loading_max:.1f} %"))
    progress(1.0)
    return res
