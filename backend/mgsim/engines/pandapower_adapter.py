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

from ..model import NetworkModel
from ..results import (BranchResult, BusResult, InjectionResult, IslandResult,
                       LoadflowResult)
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
            loadflow=True, loadflow_islanded=True,
            notes=["P0 仅开放对称潮流；短路与时序在后续阶段接入",
                   "孤岛潮流只含有功-频率下垂的稳态分担"],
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
                 ("storage", model.storages), ("syncgen", model.syncgens))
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
                sign = -1.0 if table == "storage" else 1.0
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
