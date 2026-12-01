"""pandapower 适配器：规范模型 -> pandapower 网络，逐电气岛计算潮流。

建模约定
--------
- 每个带电的电气岛单独建一个 pandapower 网络求解，互不影响。
- 并网岛：外部电网为平衡节点；构网型储能与同步机按 PV 节点（受容量限制的无功上下限）。
- 孤岛：构网型储能与同步机为下垂控制电压源，不平衡功率按 K = Sn / (下垂 × fn)
  [MW/Hz] 的比例分担（pandapower 的分布式平衡），稳态频率偏差由本模块后算：
      Δf = -Σ(P_i - P_set,i) / ΣK_i
  只反映一次调频（下垂）的稳态结果，不含二次调节，不含无功-电压下垂。
- 跟网型储能按 PQ 注入。
"""
from __future__ import annotations

import math
import re

import pandapower as pp
import pandapower.shortcircuit as ppsc

from ..model import NetworkModel
from ..grounding import analyse_grounding, parse_vector_group
from ..results import (BranchResult, BusResult, BusScResult, InjectionResult, IslandResult,
                       LoadflowResult, ScValue, ShortCircuitResult)
from ..topology import Island, find_islands
from ..validate import Issue
from .base import Capabilities, EngineAdapter


def _shift_degree(vector_group: str) -> float:
    m = re.search(r"(\d+)\s*$", vector_group or "")
    return (int(m.group(1)) % 12) * 30.0 if m else 0.0


def _num(v) -> float | None:
    v = float(v)
    return None if math.isnan(v) else v


class PandapowerAdapter(EngineAdapter):
    name = "pandapower"

    def capabilities(self) -> Capabilities:
        return Capabilities(
            name=self.name, label="pandapower", available=True, version=pp.__version__,
            loadflow=True, loadflow_islanded=True, shortcircuit_iec60909=True,
            notes=["孤岛潮流只含有功-频率下垂的稳态分担",
                   "短路按 IEC 60909 等效电压源法；纯逆变器孤岛只给限流倍数叠加的估算值",
                   "时序潮流在后续阶段接入"],
        )

    # ------------------------------------------------------------------ build
    def build_island_net(self, model: NetworkModel, isl: Island):
        """返回 (net, idx)，idx 为 {规范模型元件 id: (pandapower 表名, 行号)}。"""
        net = pp.create_empty_network(f_hz=model.meta.f_hz, sn_mva=model.meta.sn_base_mva)
        bs = set(isl.buses)
        idx: dict[str, tuple[str, int]] = {}
        bus_idx: dict[str, int] = {}
        for b in model.buses:
            if b.id in bs:
                bus_idx[b.id] = pp.create_bus(net, vn_kv=b.vn_kv, name=b.id)
                idx[b.id] = ("bus", bus_idx[b.id])

        for g in model.ext_grids:
            if g.in_service and g.bus in bs:
                kw = {}
                if g.sk_max_mva:
                    kw["s_sc_max_mva"] = g.sk_max_mva
                if g.sk_min_mva:
                    kw["s_sc_min_mva"] = g.sk_min_mva
                if g.rx_max is not None:
                    kw["rx_max"] = g.rx_max
                if g.rx_min is not None:
                    kw["rx_min"] = g.rx_min
                idx[g.id] = ("ext_grid", pp.create_ext_grid(
                    net, bus_idx[g.bus], vm_pu=g.vm_pu, va_degree=g.va_deg, name=g.id, **kw))

        for ln in model.lines:
            if ln.in_service and ln.from_bus in bs and ln.to_bus in bs:
                idx[ln.id] = ("line", pp.create_line_from_parameters(
                    net, bus_idx[ln.from_bus], bus_idx[ln.to_bus], length_km=ln.length_km,
                    r_ohm_per_km=ln.r_ohm_per_km, x_ohm_per_km=ln.x_ohm_per_km,
                    c_nf_per_km=ln.c_nf_per_km, max_i_ka=ln.max_i_ka,
                    parallel=ln.parallel, name=ln.id))

        for tr in model.trafos:
            if tr.in_service and tr.hv_bus in bs and tr.lv_bus in bs:
                kw = {}
                if tr.tap_step_percent:
                    kw = dict(tap_side=tr.tap_side, tap_pos=tr.tap_pos, tap_neutral=tr.tap_neutral,
                              tap_min=tr.tap_min, tap_max=tr.tap_max,
                              tap_step_percent=tr.tap_step_percent, tap_changer_type="Ratio")
                idx[tr.id] = ("trafo", pp.create_transformer_from_parameters(
                    net, bus_idx[tr.hv_bus], bus_idx[tr.lv_bus], sn_mva=tr.sn_mva,
                    vn_hv_kv=tr.vn_hv_kv, vn_lv_kv=tr.vn_lv_kv, vk_percent=tr.vk_percent,
                    vkr_percent=tr.vkr_percent, pfe_kw=tr.pfe_kw, i0_percent=tr.i0_percent,
                    shift_degree=_shift_degree(tr.vector_group),
                    vector_group=tr.vector_group, name=tr.id, **kw))

        for sw in model.switches:
            if sw.in_service and sw.closed and sw.bus_a in bs and sw.bus_b in bs \
                    and sw.bus_a != sw.bus_b:
                pp.create_switch(net, bus_idx[sw.bus_a], bus_idx[sw.bus_b], et="b",
                                 closed=True, name=sw.id)

        for ld in model.loads:
            if ld.in_service and ld.bus in bs:
                idx[ld.id] = ("load", pp.create_load(net, bus_idx[ld.bus], p_mw=ld.p_mw,
                                                     q_mvar=ld.q_mvar, name=ld.id))
        for sg in model.sgens:
            if sg.in_service and sg.bus in bs:
                idx[sg.id] = ("sgen", pp.create_sgen(net, bus_idx[sg.bus], p_mw=sg.p_mw,
                                                     q_mvar=sg.q_mvar, sn_mva=sg.sn_mva, name=sg.id))

        islanded = isl.mode == "island"
        first_slack = True

        def add_forming(el):
            nonlocal first_slack
            k = el.sn_mva / (el.droop_percent / 100.0 * model.meta.f_hz)  # MW/Hz
            qlim = math.sqrt(max(el.sn_mva ** 2 - el.p_mw ** 2, 0.0))
            i = pp.create_gen(net, bus_idx[el.bus], p_mw=el.p_mw, vm_pu=el.vm_pu,
                              sn_mva=el.sn_mva, name=el.id,
                              slack=islanded and first_slack,
                              slack_weight=k if islanded else 0.0,
                              min_q_mvar=-qlim, max_q_mvar=qlim)
            idx[el.id] = ("gen", i)
            first_slack = False

        for st in model.storages:
            if not (st.in_service and st.bus in bs):
                continue
            if st.control == "gfm":
                add_forming(st)
            else:
                # pandapower 的 storage 为负荷惯例（正为充电），此处取反
                idx[st.id] = ("storage", pp.create_storage(
                    net, bus_idx[st.bus], p_mw=-st.p_mw, q_mvar=-st.q_mvar,
                    max_e_mwh=st.e_mwh, soc_percent=st.soc_percent, sn_mva=st.sn_mva, name=st.id))
        for g in model.syncgens:
            if g.in_service and g.bus in bs:
                add_forming(g)
        for c in model.compensators:
            if not (c.in_service and c.bus in bs):
                continue
            if c.kind == "svg":
                # SVG：定电压、无功受额定容量限制的 PV 节点，有功为零，不参与频率调节
                idx[c.id] = ("gen", pp.create_gen(
                    net, bus_idx[c.bus], p_mw=0.0, vm_pu=c.vm_pu, sn_mva=c.q_mvar, name=c.id,
                    slack=False, slack_weight=0.0, min_q_mvar=-c.q_mvar, max_q_mvar=c.q_mvar))
            else:
                # pandapower 的并联元件 q 为吸收：电容器取负
                q = -c.q_mvar if c.kind == "capacitor" else c.q_mvar
                vn_bus = next(b.vn_kv for b in model.buses if b.id == c.bus)
                idx[c.id] = ("shunt", pp.create_shunt(net, bus_idx[c.bus], q_mvar=q, p_mw=0.0, vn_kv=vn_bus,
                                                      step=min(c.steps_on, c.steps_max), max_step=c.steps_max,
                                                      name=c.id))
        return net, idx

    # -------------------------------------------------------------------- run
    def run_loadflow(self, model: NetworkModel) -> LoadflowResult:
        res = LoadflowResult(engine=self.name, engine_version=pp.__version__, converged=True)
        buses = {b.id: b for b in model.buses}
        for b in model.buses:
            res.buses[b.id] = BusResult(energized=False)
        for ln in model.lines:
            res.branches[ln.id] = BranchResult(kind="line", energized=False)
        for tr in model.trafos:
            res.branches[tr.id] = BranchResult(kind="trafo", energized=False)
        kinds = (("ext_grid", model.ext_grids), ("load", model.loads), ("sgen", model.sgens),
                 ("storage", model.storages), ("syncgen", model.syncgens),
                 ("comp", model.compensators))
        elements = {}
        for kind, coll in kinds:
            for el in coll:
                res.injections[el.id] = InjectionResult(kind=kind, energized=False)
                elements[el.id] = el

        for isl in find_islands(model):
            ir = IslandResult(index=isl.index, mode=isl.mode, buses=isl.buses,
                              converged=False, forming=isl.forming)
            res.islands.append(ir)
            if isl.mode == "dead":
                ir.converged = True
                continue
            net, idx = self.build_island_net(model, isl)
            try:
                if isl.mode == "island" and len(net.line) == 0 and len(net.trafo) == 0:
                    # 无支路的孤岛（全部母线经闭合开关并为一个电气节点）：
                    # pandapower 的分布式平衡在此退化情形下无法求解，直接按下垂解析计算。
                    self._solve_single_node_island(net)
                elif isl.mode == "island":
                    pp.runpp(net, distributed_slack=True, calculate_voltage_angles=True,
                             init="flat")
                else:
                    pp.runpp(net, enforce_q_lims=len(net.gen) > 0,
                             calculate_voltage_angles=True, init="auto")
            except Exception as exc:  # 不收敛或建模错误都按该岛失败处理
                res.converged = False
                res.issues.append(Issue(severity="error", code="LF_FAILED", element=isl.buses[0],
                                        message=f"电气岛 {isl.index + 1} 潮流计算失败：{exc}"))
                continue
            ir.converged = True
            self._collect(model, isl, ir, net, idx, res, buses, elements)
        return res

    @staticmethod
    def _solve_single_node_island(net):
        p_net = (net.load.p_mw.sum() + net.storage.p_mw.sum() - net.sgen.p_mw.sum())
        q_net = (net.load.q_mvar.sum() + net.storage.q_mvar.sum() - net.sgen.q_mvar.sum())
        dp = p_net - net.gen.p_mw.sum()
        w = net.gen.slack_weight / net.gen.slack_weight.sum()
        sn_share = net.gen.sn_mva / net.gen.sn_mva.sum()
        net["res_gen"] = net.gen[[]].assign(p_mw=net.gen.p_mw + dp * w, q_mvar=q_net * sn_share)
        vm = float(net.gen.vm_pu.iloc[0])
        if len(net.shunt):  # 单节点孤岛不计并联补偿的无功平衡，只给出其额定出力
            net["res_shunt"] = net.shunt[[]].assign(p_mw=0.0, q_mvar=net.shunt.q_mvar * net.shunt.step * vm ** 2)
        net["res_bus"] = net.bus[[]].assign(vm_pu=vm, va_degree=0.0)
        for t in ("load", "sgen", "storage"):
            net[f"res_{t}"] = net[t][["p_mw", "q_mvar"]].copy()

    def _collect(self, model, isl, ir, net, idx, res, buses, elements):
        meta = model.meta
        for eid, (table, i) in idx.items():
            if table == "bus":
                r = net.res_bus.loc[i]
                vm = _num(r.vm_pu)
                br = res.buses[eid]
                br.energized = vm is not None
                if vm is None:
                    continue
                br.vm_pu, br.va_deg = vm, _num(r.va_degree)
                vn = buses[eid].vn_kv
                br.v_kv = vm * vn
                br.deviation_pct = (vm - 1.0) * 100.0
                for lim in meta.voltage_limits:
                    if lim.vn_min_kv < vn <= lim.vn_max_kv:
                        if not (lim.lower_pct - 1e-9 <= br.deviation_pct <= lim.upper_pct + 1e-9):
                            br.violation = True
                            res.issues.append(Issue(
                                severity="warning", code="V_LIMIT", element=eid,
                                message=f"母线 {buses[eid].name or eid} 电压偏差 {br.deviation_pct:+.2f} % "
                                        f"超出限值 [{lim.lower_pct:+g} %, {lim.upper_pct:+g} %]"))
                        break
            elif table == "line":
                r = net.res_line.loc[i]
                res.branches[eid] = BranchResult(
                    kind="line", energized=True, loading_percent=_num(r.loading_percent),
                    i_ka=_num(r.i_ka), p_from_mw=_num(r.p_from_mw), q_from_mvar=_num(r.q_from_mvar),
                    p_to_mw=_num(r.p_to_mw), q_to_mvar=_num(r.q_to_mvar), pl_mw=_num(r.pl_mw))
            elif table == "trafo":
                r = net.res_trafo.loc[i]
                res.branches[eid] = BranchResult(
                    kind="trafo", energized=True, loading_percent=_num(r.loading_percent),
                    i_ka=_num(r.i_hv_ka), p_from_mw=_num(r.p_hv_mw), q_from_mvar=_num(r.q_hv_mvar),
                    p_to_mw=_num(r.p_lv_mw), q_to_mvar=_num(r.q_lv_mvar), pl_mw=_num(r.pl_mw))
            else:
                r = getattr(net, f"res_{table}").loc[i]
                sign = -1.0 if table in ("storage", "shunt") else 1.0
                inj = res.injections[eid]
                inj.energized = True
                inj.p_mw, inj.q_mvar = sign * float(r.p_mw), sign * float(r.q_mvar)
                sn = getattr(elements[eid], "sn_mva", None)
                if sn:
                    inj.s_loading_percent = math.hypot(inj.p_mw, inj.q_mvar) / sn * 100.0
                    if inj.s_loading_percent > 100.0 + 1e-6:
                        res.issues.append(Issue(
                            severity="warning", code="S_LIMIT", element=eid,
                            message=f"{elements[eid].name or eid} 视在功率 "
                                    f"{math.hypot(inj.p_mw, inj.q_mvar):.3f} MVA，为额定容量的 "
                                    f"{inj.s_loading_percent:.1f} %"))

        for eid, br in res.branches.items():
            if br.energized and br.loading_percent is not None and eid in idx \
                    and br.loading_percent > meta.max_loading_percent + 1e-9:
                br.violation = True
                name = next((e.name for e in model.lines + model.trafos if e.id == eid), "") or eid
                res.issues.append(Issue(severity="warning", code="LOADING", element=eid,
                                        message=f"{name} 负载率 {br.loading_percent:.1f} % 超过 "
                                                f"{meta.max_loading_percent:g} %"))

        mine = [res.injections[e] for e, (t, _) in idx.items() if t not in ("bus", "line", "trafo")]
        ir.p_load_mw = sum(i.p_mw for i in mine if i.kind == "load")
        ir.p_grid_mw = sum(i.p_mw for i in mine if i.kind == "ext_grid")
        ir.p_gen_mw = sum(i.p_mw for i in mine if i.kind in ("sgen", "storage", "syncgen"))
        ir.losses_mw = ir.p_grid_mw + ir.p_gen_mw - ir.p_load_mw

        if isl.mode == "island":
            k_sum, dp = 0.0, 0.0
            for eid in isl.forming:
                el = elements[eid]
                k_sum += el.sn_mva / (el.droop_percent / 100.0 * meta.f_hz)
                dp += res.injections[eid].p_mw - el.p_mw
            ir.delta_f_hz = -dp / k_sum
            ir.f_hz = meta.f_hz + ir.delta_f_hz
        else:
            ir.f_hz, ir.delta_f_hz = meta.f_hz, 0.0


# ---------------------------------------------------------------- short circuit
def _pp_vector_group(tr) -> str | None:
    """pandapower 的零序模型用不带钟点数的联结组；中性点非直接接地的星形按不接地处理。"""
    vg = parse_vector_group(tr.vector_group)
    if vg is None:
        return None
    hv, lv = vg
    if hv in ("YN", "ZN") and tr.hv_neutral != "solid":
        hv = hv[0]
    if lv in ("yn", "zn") and tr.lv_neutral != "solid":
        lv = lv[0]
    return hv + lv


def _build_sc_net(model: NetworkModel, isl: Island, case: str, zero_seq: bool):
    """短路计算网络。返回 (net, bus_idx, notes)。负荷不计；case=min 时不计逆变型电源。"""
    net = pp.create_empty_network(f_hz=model.meta.f_hz, sn_mva=model.meta.sn_base_mva)
    bs = set(isl.buses)
    notes: list[str] = []
    bus_idx = {b.id: pp.create_bus(net, vn_kv=b.vn_kv, name=b.id) for b in model.buses if b.id in bs}
    vn = {b.id: b.vn_kv for b in model.buses}

    for g in model.ext_grids:
        if not (g.in_service and g.bus in bs):
            continue
        sk = g.sk_max_mva if case == "max" else g.sk_min_mva
        rx = g.rx_max if case == "max" else g.rx_min
        x0x = g.x0x_max if case == "max" else g.x0x_min
        r0x0 = g.r0x0_max if case == "max" else g.r0x0_min
        if sk is None:
            raise ValueError(f"{g.name or g.id} 未给出{'最大' if case == 'max' else '最小'}方式短路容量")
        if rx is None:
            rx = 0.1
            notes.append(f"{g.name or g.id} 未给出 R/X，按 0.1 假设")
        if zero_seq and (x0x is None or r0x0 is None):
            x0x, r0x0 = x0x if x0x is not None else 1.0, r0x0 if r0x0 is not None else rx
            notes.append(f"{g.name or g.id} 未给出零序参数，按 X0/X1 = 1、R0/X0 = R/X 假设")
        kw = dict(s_sc_max_mva=sk, s_sc_min_mva=sk, rx_max=rx, rx_min=rx)
        if zero_seq:
            kw.update(x0x_max=x0x, r0x0_max=r0x0, x0x_min=x0x, r0x0_min=r0x0)
        pp.create_ext_grid(net, bus_idx[g.bus], vm_pu=g.vm_pu, name=g.id, **kw)

    for ln in model.lines:
        if ln.in_service and ln.from_bus in bs and ln.to_bus in bs:
            kw = {}
            if zero_seq:
                if ln.r0_ohm_per_km is None or ln.x0_ohm_per_km is None:
                    raise ValueError(f"线路 {ln.name or ln.id} 缺零序阻抗 r0/x0")
                kw = dict(r0_ohm_per_km=ln.r0_ohm_per_km, x0_ohm_per_km=ln.x0_ohm_per_km,
                          c0_nf_per_km=ln.c0_nf_per_km if ln.c0_nf_per_km is not None else ln.c_nf_per_km)
            pp.create_line_from_parameters(
                net, bus_idx[ln.from_bus], bus_idx[ln.to_bus], length_km=ln.length_km,
                r_ohm_per_km=ln.r_ohm_per_km, x_ohm_per_km=ln.x_ohm_per_km, c_nf_per_km=ln.c_nf_per_km,
                max_i_ka=ln.max_i_ka, parallel=ln.parallel, endtemp_degree=ln.endtemp_degree,
                name=ln.id, **kw)

    for tr in model.trafos:
        if tr.in_service and tr.hv_bus in bs and tr.lv_bus in bs:
            kw = {}
            if zero_seq:
                vg = _pp_vector_group(tr)
                if vg is None:
                    raise ValueError(f"变压器 {tr.name or tr.id} 的联结组 {tr.vector_group!r} 无法识别")
                kw = dict(vector_group=vg, vk0_percent=tr.vk0_percent or tr.vk_percent,
                          vkr0_percent=tr.vkr0_percent if tr.vkr0_percent is not None else tr.vkr_percent,
                          mag0_percent=tr.mag0_percent, mag0_rx=0.0, si0_hv_partial=tr.si0_hv_partial)
            pp.create_transformer_from_parameters(
                net, bus_idx[tr.hv_bus], bus_idx[tr.lv_bus], sn_mva=tr.sn_mva, vn_hv_kv=tr.vn_hv_kv,
                vn_lv_kv=tr.vn_lv_kv, vk_percent=tr.vk_percent, vkr_percent=tr.vkr_percent,
                pfe_kw=tr.pfe_kw, i0_percent=tr.i0_percent,
                shift_degree=_shift_degree(tr.vector_group), name=tr.id, **kw)

    for sw in model.switches:
        if sw.in_service and sw.closed and sw.bus_a in bs and sw.bus_b in bs and sw.bus_a != sw.bus_b:
            pp.create_switch(net, bus_idx[sw.bus_a], bus_idx[sw.bus_b], et="b", closed=True)

    for g in model.syncgens:
        if g.in_service and g.bus in bs:
            pp.create_gen(net, bus_idx[g.bus], p_mw=g.p_mw, vm_pu=g.vm_pu, sn_mva=g.sn_mva,
                          vn_kv=vn[g.bus], xdss_pu=g.xdss_pu, rdss_ohm=g.rdss_ohm, cos_phi=g.cos_phi,
                          name=g.id)
    if case == "max":
        for el in list(model.sgens) + list(model.storages):
            if el.in_service and el.bus in bs and el.k_fault:
                pp.create_sgen(net, bus_idx[el.bus], p_mw=0.0, sn_mva=el.sn_mva, k=el.k_fault,
                               rx=0.1, current_source=True, name=el.id)
    return net, bus_idx, notes


def _island_bound(model: NetworkModel, isl: Island, sources, stiff: bool) -> dict[str, float]:
    """纯逆变器孤岛的三相短路电流边界。

    把 sources 中的每台逆变器换成其出口母线上的等效电压源后按等效电压源法求解：
    stiff=True 时短路容量取极大值（出口电压刚性，得上界的网络限制部分）；
    stiff=False 时短路容量取 k·Sn（内电势串联 1/k 标幺阻抗，出口短路恰为 k·In，得下界）。
    """
    if not sources:
        return {}
    net = pp.create_empty_network(f_hz=model.meta.f_hz, sn_mva=model.meta.sn_base_mva)
    bs = set(isl.buses)
    bus_idx = {b.id: pp.create_bus(net, vn_kv=b.vn_kv) for b in model.buses if b.id in bs}
    for ln in model.lines:
        if ln.in_service and ln.from_bus in bs and ln.to_bus in bs:
            pp.create_line_from_parameters(
                net, bus_idx[ln.from_bus], bus_idx[ln.to_bus], length_km=ln.length_km,
                r_ohm_per_km=ln.r_ohm_per_km, x_ohm_per_km=ln.x_ohm_per_km, c_nf_per_km=ln.c_nf_per_km,
                max_i_ka=ln.max_i_ka, parallel=ln.parallel, endtemp_degree=ln.endtemp_degree)
    for tr in model.trafos:
        if tr.in_service and tr.hv_bus in bs and tr.lv_bus in bs:
            pp.create_transformer_from_parameters(
                net, bus_idx[tr.hv_bus], bus_idx[tr.lv_bus], sn_mva=tr.sn_mva, vn_hv_kv=tr.vn_hv_kv,
                vn_lv_kv=tr.vn_lv_kv, vk_percent=tr.vk_percent, vkr_percent=tr.vkr_percent,
                pfe_kw=tr.pfe_kw, i0_percent=tr.i0_percent)
    for sw in model.switches:
        if sw.in_service and sw.closed and sw.bus_a in bs and sw.bus_b in bs and sw.bus_a != sw.bus_b:
            pp.create_switch(net, bus_idx[sw.bus_a], bus_idx[sw.bus_b], et="b", closed=True)
    for e in sources:
        sk = 1e7 if stiff else e.k_fault * e.sn_mva
        pp.create_ext_grid(net, bus_idx[e.bus], s_sc_max_mva=sk, s_sc_min_mva=sk, rx_max=0.1, rx_min=0.1)
    try:
        ppsc.calc_sc(net, fault="3ph", case="max" if stiff else "min",
                     lv_tol_percent=model.meta.lv_tol_percent)
    except Exception:
        return {}
    return {b: v for b, i in bus_idx.items() if (v := _num(net.res_bus_sc.ikss_ka[i])) is not None}


def _run_shortcircuit(self, model: NetworkModel) -> ShortCircuitResult:
    meta = model.meta
    res = ShortCircuitResult(engine=self.name, engine_version=pp.__version__,
                             standard="GB/T 15544.1 / IEC 60909-0")
    zones, _ = analyse_grounding(model)
    zone_of = {b: z for z in zones for b in z.buses}
    vn = {b.id: b.vn_kv for b in model.buses}
    name = {b.id: b.name or b.id for b in model.buses}

    def warn(sev, code, el, msg):
        res.issues.append(Issue(severity=sev, code=code, element=el, message=msg))

    converters = [e for e in list(model.sgens) + list(model.storages) if e.in_service]
    missing_k = [e for e in converters if not e.k_fault]
    if missing_k:
        warn("warning", "NO_K_FAULT", missing_k[0].id,
             "以下逆变型电源未给出故障电流倍数（厂家数据），其短路贡献未计入："
             + "、".join(e.name or e.id for e in missing_k))

    for isl in find_islands(model):
        if isl.mode == "dead":
            continue
        for b in isl.buses:
            z = zone_of.get(b)
            res.buses[b] = BusScResult(island=isl.index, vn_kv=vn[b], method="none",
                                       earth_ic_a=z.ic_a if z else None, earth_ir_a=z.ir_a if z else None)
        has_sync = any(g.in_service and g.bus in set(isl.buses) for g in model.syncgens)

        if isl.mode == "island" and not has_sync:
            # 纯逆变器孤岛：等效电压源法的前提不成立，只给限流倍数叠加的上限估算
            bs = set(isl.buses)
            mine = [e for e in converters if e.bus in bs and e.k_fault]
            gfm = [e for e in mine if getattr(e, "control", None) == "gfm"]
            s_max = sum(e.k_fault * e.sn_mva for e in mine)
            upper = _island_bound(model, isl, mine, stiff=True)
            lower = _island_bound(model, isl, gfm, stiff=False)
            for b in isl.buses:
                r = res.buses[b]
                r.method = "estimate"
                cap = s_max / (math.sqrt(3) * vn[b]) if s_max else None
                hi = min(x for x in (cap, upper.get(b)) if x is not None) if cap else None
                r.values["3ph"] = {"max": ScValue(ikss_ka=hi), "min": ScValue(ikss_ka=lower.get(b))}
            warn("warning", "SC_ESTIMATE", isl.buses[0],
                 f"电气岛 {isl.index + 1} 为纯逆变器孤岛，IEC 60909 等效电压源法不适用，三相短路电流只给上下界估算。"
                 "上界：取「全部逆变型电源限流电流之和（恒流源）」与「电源出口电压刚性时经网络阻抗的短路电流」两者较小值；"
                 "下界：只计构网型电源，按内电势串联 1/k 标幺阻抗的电压源计算。真实值在两者之间，取决于限流控制策略。"
                 "不对称故障未给出。须以厂家数据和暂态仿真验证")
            continue

        for fault in ("3ph", "2ph", "1ph"):
            for case in ("max", "min"):
                try:
                    net, bus_idx, notes = _build_sc_net(model, isl, case, zero_seq=fault == "1ph")
                    ppsc.calc_sc(net, fault=fault, case=case, ip=True, ith=True, tk_s=meta.sc_tk_s,
                                 lv_tol_percent=meta.lv_tol_percent, branch_results=False)
                except Exception as exc:
                    warn("warning", "SC_SKIPPED", isl.buses[0],
                         f"电气岛 {isl.index + 1} 的{_FAULT_CN[fault]}（{'最大' if case == 'max' else '最小'}）未计算：{exc}")
                    continue
                for n in notes:
                    if not any(i.message == n for i in res.issues):
                        warn("info", "SC_ASSUMPTION", None, n)
                for b, i in bus_idx.items():
                    r = res.buses[b]
                    z = zone_of.get(b)
                    if fault == "1ph" and not (z and z.effective):
                        continue  # 非有效接地系统的单相接地不按短路处理，见 earth_ic_a / earth_ir_a
                    row = net.res_bus_sc.loc[i]
                    r.method = "iec60909"
                    r.values.setdefault(fault, {})[case] = ScValue(
                        ikss_ka=_num(row.ikss_ka), ip_ka=_num(row.get("ip_ka", float("nan"))),
                        ith_ka=_num(row.get("ith_ka", float("nan"))))

    # 断路器开断与关合能力校核（以 Ik″ 代替开断电流 Ib，偏保守）
    for sw in model.switches:
        if not sw.in_service or sw.type != "CB":
            continue
        ik = ip = 0.0
        for b in (sw.bus_a, sw.bus_b):
            for per_case in (res.buses[b].values.values() if b in res.buses else []):
                v = per_case.get("max")
                if v:
                    ik, ip = max(ik, v.ikss_ka or 0), max(ip, v.ip_ka or 0)
        if sw.ik_break_ka and ik > sw.ik_break_ka:
            warn("error", "CB_BREAK", sw.id, f"{sw.name or sw.id} 处最大短路电流 Ik″ = {ik:.2f} kA，"
                                            f"超过额定开断电流 {sw.ik_break_ka:g} kA")
        if sw.ip_make_ka and ip > sw.ip_make_ka:
            warn("error", "CB_MAKE", sw.id, f"{sw.name or sw.id} 处峰值短路电流 ip = {ip:.2f} kA，"
                                           f"超过额定关合电流 {sw.ip_make_ka:g} kA")
    return res


_FAULT_CN = {"3ph": "三相短路", "2ph": "两相短路", "1ph": "单相接地短路"}
PandapowerAdapter.run_shortcircuit = _run_shortcircuit
