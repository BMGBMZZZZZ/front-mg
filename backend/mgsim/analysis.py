"""跨工况分析：N-1 枚举、运行方式批量计算与短路电流包络。"""
from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from .engines.base import EngineAdapter
from .grounding import analyse_grounding
from .model import NetworkModel
from .validate import Issue, has_errors, validate_model


class N1Row(BaseModel):
    element: str
    kind: str
    name: str
    converged: bool
    islanded: bool = False
    delta_f_hz: Optional[float] = None
    lost_load_mw: float = 0.0
    min_vm_pu: Optional[float] = None
    min_vm_bus: Optional[str] = None
    max_loading_percent: Optional[float] = None
    max_loading_element: Optional[str] = None
    violations: int = 0
    grounding_errors: int = 0
    severity: int = 0  # 0 正常 1 越限 2 失负荷/失接地 3 不收敛


class N1Result(BaseModel):
    rows: list[N1Row] = Field(default_factory=list)
    base_ok: bool = True


_N1_KINDS = (("line", "lines", "线路"), ("trafo", "trafos", "变压器"), ("ext_grid", "ext_grids", "外部电网"),
             ("sgen", "sgens", "跟网型电源"), ("storage", "storages", "储能"), ("syncgen", "syncgens", "同步机"))


def run_n1(model: NetworkModel, engine: EngineAdapter) -> N1Result:
    """逐一退出线路、变压器、电源，重算潮流并检查接地。母线故障需节点-开关细化后再做。"""
    out = N1Result()
    for kind, coll, _ in _N1_KINDS:
        for k, el in enumerate(getattr(model, coll)):
            if not el.in_service:
                continue
            m = model.model_copy(deep=True)
            getattr(m, coll)[k].in_service = False
            r = engine.run_loadflow(m)
            row = N1Row(element=el.id, kind=kind, name=el.name or el.id, converged=r.converged)
            row.islanded = any(i.mode == "island" for i in r.islands)
            dfs = [i.delta_f_hz for i in r.islands if i.mode == "island" and i.delta_f_hz is not None]
            row.delta_f_hz = min(dfs, key=lambda v: -abs(v)) if dfs else None
            row.lost_load_mw = sum(ld.p_mw for ld in m.loads
                                   if ld.in_service and not r.injections[ld.id].energized)
            live = [(b, v) for b, v in r.buses.items() if v.energized and v.vm_pu is not None]
            if live:
                row.min_vm_bus, v = min(live, key=lambda t: t[1].vm_pu)
                row.min_vm_pu = v.vm_pu
            loaded = [(b, v) for b, v in r.branches.items() if v.energized and v.loading_percent is not None]
            if loaded:
                row.max_loading_element, v = max(loaded, key=lambda t: t[1].loading_percent)
                row.max_loading_percent = v.loading_percent
            row.violations = sum(1 for i in r.issues if i.code in ("V_LIMIT", "LOADING", "S_LIMIT"))
            row.grounding_errors = sum(1 for i in analyse_grounding(m)[1] if i.severity == "error")
            row.severity = (3 if not r.converged else
                            2 if row.lost_load_mw > 1e-9 or row.grounding_errors else
                            1 if row.violations else 0)
            out.rows.append(row)
    out.rows.sort(key=lambda r: (-r.severity, r.kind))
    return out


class EnvelopeRow(BaseModel):
    bus: str
    vn_kv: float
    ik_max_ka: Optional[float] = None
    ik_max_case: str = ""
    ip_max_ka: Optional[float] = None
    ik_min_ka: Optional[float] = None
    ik_min_case: str = ""
    ratio: Optional[float] = None
    has_estimate: bool = False


class ScenarioSummary(BaseModel):
    id: str
    name: str
    ran: bool
    converged: bool = False
    modes: list[str] = Field(default_factory=list)
    delta_f_hz: Optional[float] = None
    p_grid_mw: Optional[float] = None
    losses_mw: Optional[float] = None
    min_vm_pu: Optional[float] = None
    max_vm_pu: Optional[float] = None
    max_loading_percent: Optional[float] = None
    errors: int = 0
    warnings: int = 0
    issues: list[Issue] = Field(default_factory=list)


class BatchResult(BaseModel):
    scenarios: list[ScenarioSummary] = Field(default_factory=list)
    envelope: list[EnvelopeRow] = Field(default_factory=list)


_FAULT_CN = {"3ph": "三相", "2ph": "两相", "1ph": "单相接地"}


def run_batch(model: NetworkModel, engine: EngineAdapter) -> BatchResult:
    """对全部运行方式计算潮流与短路，并给出各母线短路电流的最大/最小包络。

    最大值包络用于设备校核，最小值包络用于保护灵敏度校验；两者取自不同的方式与故障类型。
    """
    cases = [(s.id, s.name or s.id, model.with_state(s.state)) for s in model.scenarios] \
        or [("current", "当前状态", model)]
    out = BatchResult()
    env: dict[str, EnvelopeRow] = {b.id: EnvelopeRow(bus=b.id, vn_kv=b.vn_kv) for b in model.buses}
    for sid, sname, m in cases:
        issues = validate_model(m)
        summ = ScenarioSummary(id=sid, name=sname, ran=not has_errors(issues))
        out.scenarios.append(summ)
        if not summ.ran:
            summ.issues = issues
            summ.errors = sum(1 for i in issues if i.severity == "error")
            summ.warnings = sum(1 for i in issues if i.severity == "warning")
            continue
        lf = engine.run_loadflow(m)
        sc = engine.run_shortcircuit(m)
        issues = issues + lf.issues + sc.issues
        summ.issues, summ.converged = issues, lf.converged
        summ.errors = sum(1 for i in issues if i.severity == "error")
        summ.warnings = sum(1 for i in issues if i.severity == "warning")
        summ.modes = sorted({i.mode for i in lf.islands})
        dfs = [i.delta_f_hz for i in lf.islands if i.mode == "island" and i.delta_f_hz is not None]
        summ.delta_f_hz = dfs[0] if dfs else None
        summ.p_grid_mw = sum(i.p_grid_mw for i in lf.islands)
        summ.losses_mw = sum(i.losses_mw or 0 for i in lf.islands)
        vms = [v.vm_pu for v in lf.buses.values() if v.energized and v.vm_pu is not None]
        summ.min_vm_pu, summ.max_vm_pu = (min(vms), max(vms)) if vms else (None, None)
        lds = [v.loading_percent for v in lf.branches.values() if v.energized and v.loading_percent is not None]
        summ.max_loading_percent = max(lds) if lds else None

        for bus, r in sc.buses.items():
            e = env[bus]
            e.has_estimate = e.has_estimate or r.method == "estimate"
            for fault, per_case in r.values.items():
                tag = f"{sname} / {_FAULT_CN[fault]}" + ("（估算）" if r.method == "estimate" else "")
                mx, mn = per_case.get("max"), per_case.get("min")
                if mx and mx.ikss_ka is not None and (e.ik_max_ka is None or mx.ikss_ka > e.ik_max_ka):
                    e.ik_max_ka, e.ik_max_case = mx.ikss_ka, tag
                if mx and mx.ip_ka is not None and (e.ip_max_ka is None or mx.ip_ka > e.ip_max_ka):
                    e.ip_max_ka = mx.ip_ka
                if mn and mn.ikss_ka is not None and (e.ik_min_ka is None or mn.ikss_ka < e.ik_min_ka):
                    e.ik_min_ka, e.ik_min_case = mn.ikss_ka, tag
    for e in env.values():
        if e.ik_max_ka and e.ik_min_ka:
            e.ratio = e.ik_max_ka / e.ik_min_ka
        if e.ik_max_ka is not None or e.ik_min_ka is not None:
            out.envelope.append(e)
    return out
