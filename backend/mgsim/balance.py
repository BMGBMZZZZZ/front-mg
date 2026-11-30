"""电力电量平衡（M2）：单节点铜板模型，不计网络约束与网损。

输入输出
--------
输入：模型中投运的负荷、跟网型电源、同步机、储能及其时序曲线；meta.dispatch 调度参数。
输出：系统级时序（负荷、可发、实发、储能、SOC、下网、弃电、缺电）、电量指标、电力充裕度。

假设
----
- 全部储能聚合为一台：功率上限 ΣSn，能量 ΣE，按额定容量比例分摊到各台。
- 同步机按有功设定值恒定出力，不参与弃电。
- 弃电在全部跟网型电源间按可发功率等比例分摊。
- 是否孤岛由拓扑自动判定：没有任何带负荷或储能的并网电气岛时按孤岛计算（上下网均为 0）。
- 功率因数、无功、电压均不在本模块考虑；网络可行性由时序潮流（M5）检验。
"""
from __future__ import annotations

import math
from typing import Optional

import numpy as np
from pydantic import BaseModel, Field

from .model import NetworkModel
from .topology import find_islands
from .validate import Issue


def _resample(values: list[float], src: int, dst: int) -> np.ndarray:
    v = np.asarray(values, dtype=float)
    if src == dst or v.size == 0:
        return v
    if src > dst:  # 60 -> 15：保持
        return np.repeat(v, src // dst)
    k = dst // src  # 15 -> 60：取平均
    return v[: v.size // k * k].reshape(-1, k).mean(axis=1)


def resolve_profiles(model: NetworkModel) -> tuple[int, dict[str, np.ndarray]]:
    """返回 (步数, {曲线 id: 按仿真步长重采样并循环到该步数的数组})。"""
    step = model.meta.ts_step_min
    per_day = 24 * 60 // step
    res = {p.id: _resample(p.values, p.step_min, step) for p in model.profiles if p.values}
    used = {el.profile for el in list(model.loads) + list(model.sgens) if el.profile in res}
    if model.meta.ts_days:
        n = model.meta.ts_days * per_day
    else:
        n = max([res[i].size for i in used], default=per_day)
    return n, {i: np.resize(v, n) for i, v in res.items()}


class BalanceResult(BaseModel):
    step_min: int
    n_steps: int
    islanded: bool
    series: dict[str, list[float]] = Field(default_factory=dict)
    kpis: dict[str, Optional[float]] = Field(default_factory=dict)
    adequacy: dict[str, Optional[float]] = Field(default_factory=dict)
    issues: list[Issue] = Field(default_factory=list)


class Dispatch:
    """平衡计算的完整结果，含供时序潮流使用的逐元件功率。"""

    def __init__(self):
        self.result: BalanceResult
        self.n = 0
        self.load_factor: dict[str, np.ndarray] = {}   # 负荷倍数
        self.sgen_p: dict[str, np.ndarray] = {}        # 跟网型电源实发功率 MW
        self.storage_p: dict[str, np.ndarray] = {}     # 储能功率 MW，放电为正


def run_balance(model: NetworkModel) -> Dispatch:
    meta, cfg = model.meta, model.meta.dispatch
    n, prof = resolve_profiles(model)
    dt = meta.ts_step_min / 60.0
    ones = np.ones(n)
    d = Dispatch()
    d.n = n
    issues: list[Issue] = []

    live: set[str] = set()
    grid_buses: set[str] = set()
    for isl in find_islands(model):
        if isl.mode != "dead":
            live.update(isl.buses)
        if isl.mode == "grid":
            grid_buses.update(isl.buses)
    on = lambda el: el.in_service and el.bus in live  # noqa: E731

    loads = [e for e in model.loads if on(e)]
    sgens = [e for e in model.sgens if on(e)]
    stores = [e for e in model.storages if on(e)]
    syncs = [e for e in model.syncgens if on(e)]
    islanded = not any(e.bus in grid_buses for e in loads + stores)

    p_load = np.zeros(n)
    for e in loads:
        d.load_factor[e.id] = prof.get(e.profile, ones)
        p_load += e.p_mw * d.load_factor[e.id]
    avail = {e.id: e.p_mw * prof.get(e.profile, ones) for e in sgens}
    p_avail = sum(avail.values(), np.zeros(n))
    p_sync = sum(e.p_mw for e in syncs)

    p_max = sum(e.sn_mva for e in stores)
    e_cap = sum(e.e_mwh for e in stores)
    e_min, e_max = e_cap * cfg.soc_min_percent / 100, e_cap * cfg.soc_max_percent / 100
    e_now = min(max(sum(e.e_mwh * e.soc_percent / 100 for e in stores), e_min), e_max) if stores else 0.0
    active = cfg.strategy == "self_consumption" and e_cap > 0 and p_max > 0
    imp_max = 0.0 if islanded else (cfg.p_import_max_mw if cfg.p_import_max_mw is not None else math.inf)
    exp_max = 0.0 if islanded else (cfg.p_export_max_mw if cfg.p_export_max_mw is not None else math.inf)

    sto, soc, grid, curt, unmet = (np.zeros(n) for _ in range(5))
    for t in range(n):
        net = p_load[t] - p_avail[t] - p_sync
        if net < 0:
            surplus = -net
            ch = min(surplus, p_max, (e_max - e_now) / (cfg.eff_charge * dt)) if active else 0.0
            ch = max(ch, 0.0)
            ex = min(surplus - ch, exp_max)
            curt[t] = min(surplus - ch - ex, p_avail[t])  # 同步机不弃
            sto[t], grid[t] = -ch, -ex - (surplus - ch - ex - curt[t])
            e_now += ch * cfg.eff_charge * dt
        else:
            dis = min(net, p_max, (e_now - e_min) * cfg.eff_discharge / dt) if active else 0.0
            dis = max(dis, 0.0)
            im = min(net - dis, imp_max)
            unmet[t] = net - dis - im
            sto[t], grid[t] = dis, im
            e_now -= dis / cfg.eff_discharge * dt
        soc[t] = e_now / e_cap * 100 if e_cap else 0.0

    used = p_avail - curt
    ratio = np.divide(used, p_avail, out=np.ones(n), where=p_avail > 1e-12)
    d.sgen_p = {i: v * ratio for i, v in avail.items()}
    d.storage_p = {e.id: sto * (e.sn_mva / p_max) for e in stores} if p_max else {}

    e = lambda a: float(np.sum(a) * dt)  # noqa: E731  MW 序列 -> MWh
    imp, exp = np.clip(grid, 0, None), np.clip(-grid, 0, None)
    e_load, e_used, e_exp, e_imp, e_unmet = e(p_load), e(used) + p_sync * n * dt, e(exp), e(imp), e(unmet)
    k = d_kpis = {
        "hours": n * dt,
        "e_load_mwh": e_load, "e_gen_avail_mwh": e(p_avail) + p_sync * n * dt, "e_gen_used_mwh": e_used,
        "e_curtailed_mwh": e(curt), "e_import_mwh": e_imp, "e_export_mwh": e_exp,
        "e_charge_mwh": e(np.clip(-sto, 0, None)), "e_discharge_mwh": e(np.clip(sto, 0, None)),
        "e_unmet_mwh": e_unmet,
        "self_consumption_pct": (e_used - e_exp) / e_used * 100 if e_used > 1e-9 else None,
        "self_sufficiency_pct": (e_load - e_imp - e_unmet) / e_load * 100 if e_load > 1e-9 else None,
        "curtail_pct": e(curt) / e(p_avail) * 100 if e(p_avail) > 1e-9 else None,
        "p_load_max_mw": float(p_load.max()), "p_load_min_mw": float(p_load.min()),
        "p_net_max_mw": float((p_load - p_avail - p_sync).max()),
        "p_net_min_mw": float((p_load - p_avail - p_sync).min()),
        "p_import_max_mw": float(imp.max()), "p_export_max_mw": float(exp.max()),
        "storage_cycles": e(np.clip(sto, 0, None)) / e_cap if e_cap else None,
        "unmet_hours": float(np.count_nonzero(unmet > 1e-9) * dt),
        "curtail_hours": float(np.count_nonzero(curt > 1e-9) * dt),
    }
    form_p = sum(s.sn_mva for s in stores if s.control == "gfm") + sum(g.sn_mva for g in syncs)
    usable = (soc[-1] / 100 * e_cap - e_min) * cfg.eff_discharge if e_cap else 0.0
    avg = e_load / (n * dt) if n else 0.0
    adequacy = {
        "p_load_max_mw": k["p_load_max_mw"],
        "p_forming_mw": form_p,
        "island_margin_mw": form_p - k["p_load_max_mw"],
        "e_usable_end_mwh": max(usable, 0.0),
        "island_hours_at_avg_load": max(usable, 0.0) / avg if avg > 1e-9 else None,
        "island_hours_at_max_load": max(usable, 0.0) / k["p_load_max_mw"] if k["p_load_max_mw"] > 1e-9 else None,
    }
    if e_unmet > 1e-9:
        issues.append(Issue(severity="error", code="UNMET", element=None,
                            message=f"存在缺电：{e_unmet:.2f} MWh，{d_kpis['unmet_hours']:.2f} h。"
                                    + ("孤岛方式下电源与储能不足以保供" if islanded else "下网功率上限不足")))
    if form_p < k["p_load_max_mw"]:
        issues.append(Issue(severity="warning", code="ISLAND_CAPACITY", element=None,
                            message=f"构网源额定容量合计 {form_p:g} MVA 小于最大负荷 {k['p_load_max_mw']:.2f} MW，"
                                    "全站孤岛时不减负荷无法带全部负荷（未计光伏出力与无功需求）"))
    if stores and not any(s.control == "gfm" for s in stores) and not syncs:
        issues.append(Issue(severity="info", code="NO_FORMING", element=None, message="没有构网源，不能孤岛运行"))

    d.result = BalanceResult(
        step_min=meta.ts_step_min, n_steps=n, islanded=islanded,
        series={"load": p_load.tolist(), "gen_avail": (p_avail + p_sync).tolist(),
                "gen_used": (used + p_sync).tolist(), "storage": sto.tolist(), "soc": soc.tolist(),
                "grid": grid.tolist(), "curtailed": curt.tolist(), "unmet": unmet.tolist()},
        kpis=d_kpis, adequacy=adequacy, issues=issues)
    return d


# ------------------------------------------------------------------ 典型曲线
def typical_profiles(step_min: int = 15) -> list[dict]:
    """示意用典型日曲线（标幺值）。形状为常见工程经验的示意，不是实测或标准数据。"""
    per_day = 24 * 60 // step_min
    h = (np.arange(per_day) + 0.5) * step_min / 60.0

    def ramp(x, a, b):
        return np.clip((x - a) / (b - a), 0, 1)

    two_shift = 0.35 + 0.65 * (ramp(h, 6.5, 8.0) - ramp(h, 21.0, 23.0)) - 0.12 * np.exp(-((h - 12.25) / 0.6) ** 2)
    cont = 0.92 + 0.08 * np.sin((h - 9) / 24 * 2 * np.pi)
    office = 0.3 + 0.7 * (ramp(h, 7.5, 10.0) - ramp(h, 17.0, 21.0))
    clear = np.where((h > 6) & (h < 18), np.sin(np.pi * (h - 6) / 12), 0.0) ** 1.3
    cloudy = clear * (0.55 + 0.25 * np.sin(h * 2.7) * np.cos(h * 1.3))
    out = []
    for pid, name, kind, v in (("TP_LOAD_2SHIFT", "典型日-两班制负荷", "load", two_shift),
                               ("TP_LOAD_CONT", "典型日-连续生产负荷", "load", cont),
                               ("TP_LOAD_OFFICE", "典型日-办公商业负荷", "load", office),
                               ("TP_PV_CLEAR", "典型日-光伏晴天", "pv", clear),
                               ("TP_PV_CLOUDY", "典型日-光伏多云", "pv", cloudy)):
        out.append(dict(id=pid, name=name, kind=kind, step_min=step_min,
                        values=[round(float(x), 4) for x in np.clip(v, 0, None)],
                        note="示意曲线，非实测数据"))
    return out
