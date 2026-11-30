"""时序潮流（M5）。各元件有功取自电力电量平衡（M2）的调度结果，逐步求解潮流。

控制方式（meta.ts_control.mode）
--------------------------------
open   开环回放：分接头固定在当前档位，无功为设定值。
closed 闭环：每个时步内对启用了控制的元件迭代至稳定，顺序为
       1) 逆变器无功-电压下垂 Q(U)（松弛迭代）；
       2) 有载调压逐档调节，使低压侧母线电压回到 整定值 ± 死区；
       3) 仍过电压时对启用限发的电源降有功（割线法，目标为电压上限以下 0.002 pu）。
       分接头位置跨时步保持；有功每步从调度值重新开始，因此限发不带滞环。

局限
----
- 准稳态：不模拟调压延时、逆变器动态和控制间的时序配合，得到的是每步的稳态平衡点。
- 调度不重算：网络限发减少的电量在并网时由下网补足、孤岛时由构网源承担，储能计划不变。
- 并网时构网储能有功按调度值；孤岛时构网源按下垂承担不平衡。
- 逐母线、逐支路只保留统计量；另记录若干极值时刻的全网运行量，可回灌为运行方式。
"""
from __future__ import annotations

import math
from typing import Any, Callable, Optional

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
    tap_min: Optional[int] = None
    tap_max: Optional[int] = None
    tap_operations: Optional[int] = None


class Extreme(BaseModel):
    """极值时刻及该时刻全网运行量，可直接作为运行方式的覆盖量。"""

    key: str
    label: str
    step: int
    value: float
    unit: str
    state: dict[str, dict[str, Any]] = Field(default_factory=dict)


class TimeseriesResult(BaseModel):
    engine: str
    control: str
    step_min: int
    n_steps: int
    series: dict[str, list[Optional[float]]] = Field(default_factory=dict)
    buses: dict[str, BusStat] = Field(default_factory=dict)
    branches: dict[str, BranchStat] = Field(default_factory=dict)
    kpis: dict[str, Optional[float]] = Field(default_factory=dict)
    extremes: list[Extreme] = Field(default_factory=list)
    balance: BalanceResult
    issues: list[Issue] = Field(default_factory=list)


def _q_target(v: float, dead: float, full: float) -> float:
    """无功-电压特性，返回 -1..1（正为发出无功）。"""
    d = v - 1.0
    if abs(d) <= dead:
        return 0.0
    return -math.copysign(min(1.0, (abs(d) - dead) / max(full - dead, 1e-9)), d)


def run_timeseries(model: NetworkModel, progress: Callable[[float], None] = lambda f: None) -> TimeseriesResult:
    adapter = PandapowerAdapter()
    meta, ctl = model.meta, model.meta.ts_control
    closed = ctl.mode == "closed"
    disp: Dispatch = run_balance(model)
    n, dt = disp.n, meta.ts_step_min / 60.0
    res = TimeseriesResult(engine=f"pandapower {pp.__version__}", control=ctl.mode,
                           step_min=meta.ts_step_min, n_steps=n, balance=disp.result)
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
    sgens = {e.id: e for e in model.sgens}
    stores = {e.id: e for e in model.storages}
    trafos = {e.id: e for e in model.trafos}

    nan = np.full(n, np.nan)
    vm_min, vm_max, load_max = nan.copy(), nan.copy(), nan.copy()
    losses, grid_p, grid_q, dfreq = np.zeros(n), np.zeros(n), np.zeros(n), nan.copy()
    net_curt = np.zeros(n)
    failed = np.zeros(n, dtype=bool)
    ctrl_fail = np.zeros(n, dtype=bool)
    v_viol, overload = np.zeros(n, dtype=bool), np.zeros(n, dtype=bool)
    e_form_actual = 0.0
    tap_series: dict[str, np.ndarray] = {}
    # 逐步记录的运行量，用于极值时刻回灌：{元件 id: {字段: 数组}}
    rec: dict[str, dict[str, np.ndarray]] = {}

    islands = [i for i in find_islands(model) if i.mode != "dead"]
    for k, isl in enumerate(islands):
        net, idx = adapter.build_island_net(model, isl)
        by = lambda table: [(eid, i) for eid, (t, i) in idx.items() if t == table]  # noqa: E731
        bus_rows, line_rows, trafo_rows = by("bus"), by("line"), by("trafo")
        b_ids = [e for e, _ in bus_rows]
        b_pos = [i for _, i in bus_rows]
        row_bus = {i: e for e, i in bus_rows}
        lo = np.array([lim[e][0] for e in b_ids])
        hi = np.array([lim[e][1] for e in b_ids])
        ld = by("load")
        ld_rows = [i for _, i in ld]
        ld_p = np.array([loads[e].p_mw * disp.load_factor[e] for e, _ in ld]).reshape(len(ld), n)
        ld_q = np.array([loads[e].q_mvar * disp.load_factor[e] for e, _ in ld]).reshape(len(ld), n)
        for j, (e, _) in enumerate(ld):
            rec[e] = {"p_mw": ld_p[j], "q_mvar": ld_q[j]}
        sg = by("sgen")
        sg_rows = [i for _, i in sg]
        sg_p = np.array([disp.sgen_p[e] for e, _ in sg]).reshape(len(sg), n)
        sg_act = sg_p.copy()
        for j, (e, _) in enumerate(sg):
            rec[e] = {"p_mw": sg_act[j]}
        st = by("storage")
        st_rows = [i for _, i in st]
        st_p = np.array([-disp.storage_p[e] for e, _ in st]).reshape(len(st), n)  # 负荷惯例
        for j, (e, _) in enumerate(st):
            rec[e] = {"p_mw": -st_p[j]}
        gn = by("gen")
        gn_rows = [i for _, i in gn]
        gn_p = np.array([disp.storage_p[e] if e in stores else np.full(n, net.gen.p_mw[i]) for e, i in gn]
                        ).reshape(len(gn), n)
        gn_sn = np.array([net.gen.sn_mva[i] for _, i in gn])
        for j, (e, _) in enumerate(gn):
            if e in stores:
                rec[e] = {"p_mw": gn_p[j]}
        k_sum = float(net.gen.slack_weight.sum()) if isl.mode == "island" else 0.0
        single = isl.mode == "island" and len(net.line) == 0 and len(net.trafo) == 0
        use_ctl = closed and not single

        # ---- 控制对象 ----
        # 无功-电压：(表, 行, 母线行, Sn, 无功上限, 符号)；sgen 的 q 为注入，storage 的 q 为吸收
        vv = []
        if use_ctl:
            for e, i in sg:
                if sgens[e].q_mode == "volt_var":
                    vv.append((e, "sgen", i, int(net.sgen.bus[i]), sgens[e].sn_mva, sgens[e].q_max_pct / 100 * sgens[e].sn_mva, 1.0))
            for e, i in st:
                if stores[e].q_mode == "volt_var":
                    vv.append((e, "storage", i, int(net.storage.bus[i]), stores[e].sn_mva, stores[e].q_max_pct / 100 * stores[e].sn_mva, -1.0))
        vv_q = np.zeros((len(vv), n))
        q_now = np.zeros(len(vv))
        for j, v in enumerate(vv):
            rec[v[0]]["q_mvar"] = vv_q[j]
        oltc = []
        if use_ctl:
            for e, i in trafo_rows:
                tr = trafos[e]
                if tr.oltc and tr.tap_step_percent > 0 and tr.tap_max > tr.tap_min:
                    oltc.append((e, i, int(net.trafo.lv_bus[i]), tr.oltc_vm_pu, tr.oltc_band_pu,
                                 1 if tr.tap_side == "hv" else -1, tr.tap_min, tr.tap_max))
        tap_arr = np.zeros((len(oltc), n), dtype=int)
        tap_ops = np.zeros(len(oltc), dtype=int)
        for j, o in enumerate(oltc):
            rec.setdefault(o[0], {})["tap_pos"] = tap_arr[j]
            tap_series[o[0]] = tap_arr[j]
        curt = []
        if use_ctl:
            for j, (e, i) in enumerate(sg):
                if sgens[e].curtail_on_ov:
                    b = int(net.sgen.bus[i])
                    curt.append((j, i, b, lim[row_bus[b]][1]))

        def solve(first: bool):
            if single:
                adapter._solve_single_node_island(net)
            elif isl.mode == "island":
                pp.runpp(net, distributed_slack=True, calculate_voltage_angles=False,
                         init="flat" if first else "results")
            else:
                pp.runpp(net, enforce_q_lims=len(net.gen) > 0, calculate_voltage_angles=False,
                         init="auto" if first else "results")

        nb, nl, nt = len(b_ids), len(line_rows), len(trafo_rows)
        s_min, s_max, s_sum = np.full(nb, np.inf), np.full(nb, -np.inf), np.zeros(nb)
        c_lo, c_hi, c_ok = np.zeros(nb), np.zeros(nb), 0
        br_max, br_sum = np.zeros(nl + nt), np.zeros(nl + nt)
        br_over, br_loss = np.zeros(nl + nt), np.zeros(nl + nt)
        first = True
        for t in range(n):
            if ld_rows:
                net.load.loc[ld_rows, "p_mw"] = ld_p[:, t]
                net.load.loc[ld_rows, "q_mvar"] = ld_q[:, t]
            if sg_rows:
                net.sgen.loc[sg_rows, "p_mw"] = sg_p[:, t]
            if st_rows:
                net.storage.loc[st_rows, "p_mw"] = st_p[:, t]
            if gn_rows:
                net.gen.loc[gn_rows, "p_mw"] = gn_p[:, t]
                q = np.sqrt(np.clip(gn_sn ** 2 - gn_p[:, t] ** 2, 0, None))
                net.gen.loc[gn_rows, "max_q_mvar"] = q
                net.gen.loc[gn_rows, "min_q_mvar"] = -q
            try:
                solve(first)
                first = False
                if use_ctl and (vv or oltc or curt):
                    prev: dict[int, tuple[float, float]] = {}
                    settled = False
                    for _ in range(ctl.max_iter):
                        vm_all = net.res_bus.vm_pu.values
                        moved = False
                        for j, (_, table, row, b, sn, cap, sign) in enumerate(vv):
                            p_abs = abs(float(net[table].at[row, "p_mw"]))
                            qmax = min(cap, math.sqrt(max(sn * sn - p_abs * p_abs, 0.0)))
                            tgt = _q_target(float(vm_all[b]), ctl.vv_dead_pu, ctl.vv_full_pu) * qmax
                            new = float(np.clip(q_now[j] + 0.6 * (tgt - q_now[j]), -qmax, qmax))
                            # 变化小于容差则不写入，保证记录的无功与最后一次潮流所用的一致
                            if abs(new - q_now[j]) > 1e-3 * sn:
                                moved = True
                                q_now[j] = new
                                net[table].at[row, "q_mvar"] = sign * new
                        if not moved:
                            for j, (_, row, b, target, band, direction, tmin, tmax) in enumerate(oltc):
                                v = float(vm_all[b])
                                pos = int(net.trafo.at[row, "tap_pos"])
                                step = direction if v > target + band else -direction if v < target - band else 0
                                if step and tmin <= pos + step <= tmax:
                                    net.trafo.at[row, "tap_pos"] = pos + step
                                    tap_ops[j] += 1
                                    moved = True
                        if not moved:
                            for j, row, b, v_up in curt:
                                v, p = float(vm_all[b]), float(net.sgen.at[row, "p_mw"])
                                if v <= v_up + 1e-4 or p <= 1e-9:
                                    continue
                                target = v_up - 0.002
                                if j in prev and abs(v - prev[j][1]) > 1e-7 and prev[j][0] > p:
                                    new = p - (v - target) * (p - prev[j][0]) / (v - prev[j][1])  # 割线法
                                else:
                                    new = p * (1 - 8.0 * (v - target))
                                prev[j] = (p, v)
                                net.sgen.at[row, "p_mw"] = float(np.clip(new, 0.0, p * 0.999))
                                moved = True
                        if not moved:
                            settled = True
                            break
                        solve(False)
                    ctrl_fail[t] = not settled
            except Exception:
                failed[t] = True
                first = True
                continue
            if sg_rows:
                sg_act[:, t] = net.sgen.p_mw.values[sg_rows]
                net_curt[t] += float((sg_p[:, t] - sg_act[:, t]).sum())
            if vv:
                vv_q[:, t] = q_now
            for j, o in enumerate(oltc):
                tap_arr[j, t] = int(net.trafo.at[o[1], "tap_pos"])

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
        for j, o in enumerate(oltc):
            s = res.branches[o[0]]
            s.tap_min, s.tap_max, s.tap_operations = int(tap_arr[j].min()), int(tap_arr[j].max()), int(tap_ops[j])

    def clean(a):
        return [None if (isinstance(x, float) and math.isnan(x)) else float(x) for x in a.tolist()]

    res.series = {"vm_min": clean(vm_min), "vm_max": clean(vm_max), "loading_max": clean(load_max),
                  "losses": clean(losses), "grid_p": clean(grid_p), "grid_q": clean(grid_q),
                  "delta_f": clean(dfreq), "net_curtail": clean(net_curt)}
    for e, arr in tap_series.items():
        res.series[f"tap:{e}"] = [float(x) for x in arr.tolist()]
    bal = disp.result.kpis
    e_imp = float(np.clip(grid_p, 0, None).sum() * dt)
    e_exp = float(np.clip(-grid_p, 0, None).sum() * dt)
    e_loss = float(losses.sum() * dt)
    res.kpis = {
        "failed_steps": float(failed.sum()), "ctrl_unsettled_steps": float(ctrl_fail.sum()),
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
        "e_net_curtailed_mwh": float(net_curt.sum() * dt),
        "tap_operations": float(sum(s.tap_operations or 0 for s in res.branches.values())),
    }

    # ---- 极值时刻 ----
    ok = ~failed
    if ok.any():
        p_load = np.asarray(disp.result.series["load"])
        p_gen = np.asarray(disp.result.series["gen_used"]) - net_curt
        cands = [("load_max", "最大负荷", p_load, "max", "MW"), ("load_min", "最小负荷", p_load, "min", "MW"),
                 ("gen_max", "最大发电", p_gen, "max", "MW"),
                 ("import_max", "最大下网", grid_p, "max", "MW"), ("export_max", "最大上网", grid_p, "min", "MW"),
                 ("vm_max", "最高电压", vm_max, "max", "pu"), ("vm_min", "最低电压", vm_min, "min", "pu"),
                 ("loading_max", "最大负载率", load_max, "max", "%"), ("df_min", "最低频率", dfreq, "min", "Hz")]
        for key, label, arr, how, unit in cands:
            a = np.where(ok, arr, np.nan)
            if np.all(np.isnan(a)) or (key == "export_max" and np.nanmin(a) >= -1e-9) \
                    or (key == "gen_max" and np.nanmax(a) <= 1e-9):
                continue
            t = int(np.nanargmax(a) if how == "max" else np.nanargmin(a))
            state = {e: {f: (int(v[t]) if f == "tap_pos" else round(float(v[t]), 6)) for f, v in fields.items()}
                     for e, fields in rec.items()}
            res.extremes.append(Extreme(key=key, label=label, step=t, value=float(a[t]), unit=unit, state=state))

    if bal["e_unmet_mwh"] > 1e-9:
        res.issues.append(Issue(
            severity="error", code="TS_UNMET", element=None,
            message=f"铜板平衡存在缺电 {bal['e_unmet_mwh']:.2f} MWh。时序潮流中这部分由平衡节点或构网源超额承担"
                    "（不受容量和 SOC 限制），相应时段的结果不代表可运行状态，须先调整电源、储能或负荷"))
    if failed.any():
        res.issues.append(Issue(severity="error", code="TS_FAILED", element=None,
                                message=f"{int(failed.sum())} 个时步潮流不收敛（首个为第 {int(np.argmax(failed)) + 1} 步）"))
    if ctrl_fail.any():
        res.issues.append(Issue(severity="warning", code="TS_CTRL", element=None,
                                message=f"{int(ctrl_fail.sum())} 个时步的控制在 {ctl.max_iter} 次迭代内未稳定"
                                        f"（首个为第 {int(np.argmax(ctrl_fail)) + 1} 步），这些时步的结果为迭代末态"))
    name = {b.id: b.name or b.id for b in model.buses}
    for e, s in res.buses.items():
        if s.hours_low or s.hours_high:
            res.issues.append(Issue(severity="warning", code="TS_V", element=e,
                                    message=f"母线 {name[e]} 电压越限：偏低 {s.hours_low:g} h，偏高 {s.hours_high:g} h"
                                            f"（范围 {s.vm_min:.4f} ~ {s.vm_max:.4f} pu）"))
    for e, s in res.branches.items():
        nm = next(x.name or x.id for x in model.lines + model.trafos if x.id == e)
        if s.hours_over:
            res.issues.append(Issue(severity="warning", code="TS_LOAD", element=e,
                                    message=f"{nm} 过载 {s.hours_over:g} h，最大负载率 {s.loading_max:.1f} %"))
        tr = trafos.get(e)
        if tr and s.tap_operations is not None and (s.tap_min == tr.tap_min or s.tap_max == tr.tap_max):
            res.issues.append(Issue(severity="info", code="TS_TAP_LIMIT", element=e,
                                    message=f"{nm} 的分接头到达过极限档位（{s.tap_min} ~ {s.tap_max}），调压能力已用尽"))
    progress(1.0)
    return res
